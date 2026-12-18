"""The /bank panel: typed deposits and withdrawals, the cap, and its notices."""

from datetime import UTC, datetime

import pytest

from butterbot.core.uptime import Uptime
from butterbot.features.economy.repository import BankAccount, EconomyRepository
from butterbot.features.economy.service import EconomyService
from butterbot.features.economy.views import BankPanel, bank_card, interest_line
from tests.fakes import (
    FakeInteraction,
    FakeUser,
    fill,
    items,
    labels,
    layout_text,
    press,
)


def notice(i):
    """The panel's one-line result, as the edit it made shows it."""
    return layout_text(i.edits[-1]["view"]).split("\n")[1]


def disabled(panel, label):
    return next(b for b in items(panel) if getattr(b, "label", None) == label).disabled


NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


@pytest.fixture
async def service(db):
    uptime = Uptime(db)
    await uptime.record_startup()
    return EconomyService(EconomyRepository(db), uptime)


async def panel_for(service, wallet, busy=False):
    await service.set_wallet(1, wallet)
    panel = BankPanel(
        service, FakeUser(), wallet, await service.bank(1), busy=lambda _: busy
    )
    panel.redraw()  # as open() does
    return panel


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
    assert notice(i) == "📥 Deposited **$20,000**."
    assert (panel.wallet, panel.bank.balance) == (30_000, 20_000)
    assert "**💰 Wallet** **$30,000** (−$20,000)" in layout_text(panel)

    await press(panel, "Withdraw all", i := FakeInteraction())
    assert notice(i) == "📤 Withdrew **$20,000**."
    assert (panel.wallet, panel.bank.balance) == (50_000, 0)
    assert disabled(panel, "Withdraw all") and not disabled(panel, "Deposit all")


async def test_deposit_stops_at_the_cap(service):
    panel = await panel_for(service, 1_500_000)
    await press(panel, "Deposit all", i := FakeInteraction())
    assert notice(i) == "📥 Deposited **$1,000,000**. Your bank is full at $1,000,000."
    assert disabled(panel, "Deposit all") and disabled(panel, "Deposit")


async def test_refusals_show_on_the_panel(service):
    panel = await panel_for(service, 100)
    await panel.move(i := FakeInteraction(), "deposit", "lots")
    assert notice(i).startswith("❌ Couldn't read `lots`")
    await panel.move(i := FakeInteraction(), "withdraw", "50")
    assert notice(i) == "❌ Your bank is empty."
    assert panel.wallet == 100


async def test_blackjack_blocks_moves(service):
    panel = await panel_for(service, 100, busy=True)
    await panel.move(i := FakeInteraction(), "deposit", "all")
    assert "Blackjack" in notice(i) and panel.bank.balance == 0


def test_someone_elses_bank_has_no_notice():
    text = layout_text([bank_card(FakeUser(), 5, BankAccount(0, 1000, 1), now=NOW)])
    assert text.split("\n")[:2] == ["## 🏦 Bank • Tester", "**💰 Wallet** **$5**"]
    assert "**📈 Interest** Deposit to earn" in text


async def test_the_amount_form_says_how_much_can_move(service):
    panel = await panel_for(service, 50_000)
    await press(panel, "Deposit", opened := FakeInteraction())
    [modal] = opened.modals
    space = panel.bank.cap - panel.bank.balance
    assert labels(modal) == {
        "Amount": f"In your wallet: $50,000 • Bank space left: ${space:,}"
    }
    fill(modal, "amount", "20k")
    await modal.on_submit(i := FakeInteraction())
    assert notice(i) == "📥 Deposited **$20,000**."

    await press(panel, "Withdraw", opened := FakeInteraction())
    assert labels(opened.modals[0]) == {"Amount": "In your bank: $20,000"}
