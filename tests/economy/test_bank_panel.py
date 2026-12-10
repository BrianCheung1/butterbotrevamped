"""The /bank panel: typed deposits and withdrawals, the cap, and its notices."""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from butterbot.core.uptime import Uptime
from butterbot.features.economy.repository import BankAccount, EconomyRepository
from butterbot.features.economy.service import EconomyService
from butterbot.features.economy.views import BankPanel, bank_embed, interest_line

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


class FakeUser:
    id, display_name, accent_color, mention = 1, "Tester", None, "<@1>"
    display_avatar = SimpleNamespace(url="https://example.com/a.png")


class FakeInteraction:
    def __init__(self):
        self.user = FakeUser()
        self.edits = []
        self.response = SimpleNamespace(edit_message=self._edit)

    async def _edit(self, **kwargs):
        self.edits.append(kwargs)

    @property
    def notice(self):
        return self.edits[-1]["embed"].description


@pytest.fixture
async def service(db):
    uptime = Uptime(db)
    await uptime.record_startup()
    return EconomyService(EconomyRepository(db), uptime)


async def panel_for(service, wallet, busy=False):
    await service.set_wallet(1, wallet)
    return BankPanel(
        service, FakeUser(), wallet, await service.bank(1), busy=lambda _: busy
    )


def test_interest_line():
    assert "Deposit to earn 0.5% a day" in interest_line(BankAccount(0, 1000, 1), NOW)
    assert interest_line(BankAccount(100, 1000, 1), NOW).startswith("Too little")
    assert interest_line(BankAccount(10_000, 20_000, 1), NOW).startswith("**+$50**")
    assert "full" in interest_line(BankAccount(20_000, 20_000, 1), NOW)
    # Interest stops at the cap.
    assert interest_line(BankAccount(19_995, 20_000, 1), NOW).startswith("**+$5**")


async def test_typed_deposit_then_withdraw_all(service):
    panel = await panel_for(service, 50_000)
    await panel.move(i := FakeInteraction(), "deposit", "20k")
    # The 1% fee comes out of what leaves the wallet.
    assert i.notice == "📥 Deposited **$19,800** ($200 fee)."
    assert (panel.wallet, panel.bank.balance) == (30_000, 19_800)
    fields = {f.name: f.value for f in i.edits[-1]["embed"].fields}
    assert "(−$20,000)" in fields["💰 Wallet"]

    await panel.withdraw_all.callback(i := FakeInteraction())
    assert i.notice == "📤 Withdrew **$19,800**."  # withdrawing is free
    assert (panel.wallet, panel.bank.balance) == (49_800, 0)
    assert panel.withdraw_all.disabled and not panel.deposit_all.disabled


async def test_deposit_stops_at_the_cap(service):
    panel = await panel_for(service, 1_500_000)
    await panel.deposit_all.callback(i := FakeInteraction())
    assert i.notice == (
        "📥 Deposited **$1,000,000** ($10,101 fee). Your bank is full at $1,000,000."
    )
    assert panel.wallet == 1_500_000 - 1_010_101
    assert panel.deposit_all.disabled and panel.deposit_button.disabled


async def test_refusals_show_on_the_panel(service):
    panel = await panel_for(service, 100)
    await panel.move(i := FakeInteraction(), "deposit", "lots")
    assert i.notice.startswith("❌ Couldn't read `lots`")
    await panel.move(i := FakeInteraction(), "withdraw", "50")
    assert i.notice == "❌ Your bank is empty."
    assert panel.wallet == 100


async def test_blackjack_blocks_moves(service):
    panel = await panel_for(service, 100, busy=True)
    await panel.move(i := FakeInteraction(), "deposit", "all")
    assert "Blackjack" in i.notice and panel.bank.balance == 0


def test_someone_elses_bank_has_no_notice():
    embed = bank_embed(FakeUser(), 5, BankAccount(0, 1000, 1), now=NOW)
    assert embed.description is None
    assert [f.name for f in embed.fields][-1] == "📈 Interest"
