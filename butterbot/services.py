"""The feature services the cogs use, built once over the database.

main.py puts each one on the bot (bot.economy, bot.gambling, ...); the tests'
FakeBot builds the same set with seeded dice, so the two can't drift apart.
"""

import random
from dataclasses import dataclass

from butterbot.core.database import DatabaseManager
from butterbot.core.uptime import Uptime
from butterbot.features.admin.repository import CommandUsageRepository
from butterbot.features.bets.repository import BetRepository
from butterbot.features.bets.service import BetService
from butterbot.features.channels.repository import GuildSettingsRepository
from butterbot.features.channels.service import ChannelService
from butterbot.features.dailygames.repository import ScoreRepository
from butterbot.features.dailygames.service import DailyGamesService
from butterbot.features.economy.repository import EconomyRepository
from butterbot.features.economy.service import EconomyService
from butterbot.features.gambling.repository import GamblingRepository
from butterbot.features.gambling.service import GamblingService
from butterbot.features.heist.repository import HeistRepository
from butterbot.features.heist.service import HeistService
from butterbot.features.logs.repository import MessageLogRepository
from butterbot.features.lottery.repository import LotteryRepository
from butterbot.features.lottery.service import LotteryService
from butterbot.features.patchnotes.repository import PatchNoteRepository
from butterbot.features.patchnotes.service import PatchNoteService
from butterbot.features.riot.repository import LinkRepository
from butterbot.features.riot.service import LinkService
from butterbot.features.stats.repository import StatsRepository
from butterbot.features.steal.repository import StealRepository
from butterbot.features.steal.service import StealService
from butterbot.features.work.repository import WorkRepository
from butterbot.features.work.service import WorkService


@dataclass(frozen=True)
class Services:
    economy: EconomyService
    gambling: GamblingService
    work: WorkService
    steal: StealService
    heist: HeistService
    lottery: LotteryService
    stats: StatsRepository
    patchnotes: PatchNoteService
    channels: ChannelService
    message_logs: MessageLogRepository
    command_usage: CommandUsageRepository
    bets: BetService
    riot_links: LinkService  # /link; Valorant and TFT register themselves on it
    daily_games: DailyGamesService  # the Activity's games (decision 0020)


def build_services(
    db: DatabaseManager, uptime: Uptime, seed: int | None = None
) -> Services:
    """Every service the cogs use. `seed`: seeded dice for tests, each game its
    own so one game's draws never shift another's; None for real randomness."""

    def dice(name: str) -> random.Random | None:
        return None if seed is None else random.Random(f"{name}:{seed}")

    economy = EconomyRepository(db)
    bets = GamblingRepository(db, economy)
    return Services(
        economy=EconomyService(economy, uptime),
        gambling=GamblingService(bets, economy, dice("gambling")),
        work=WorkService(WorkRepository(db, economy), dice("work")),
        steal=StealService(StealRepository(db, economy), dice("steal")),
        heist=HeistService(HeistRepository(db, economy, bets), dice("heist")),
        lottery=LotteryService(LotteryRepository(db, economy), dice("lottery")),
        stats=StatsRepository(db),
        patchnotes=PatchNoteService(PatchNoteRepository(db)),
        channels=ChannelService(GuildSettingsRepository(db)),
        message_logs=MessageLogRepository(db),
        command_usage=CommandUsageRepository(db),
        bets=BetService(BetRepository(db, economy)),
        riot_links=LinkService(LinkRepository(db)),
        daily_games=DailyGamesService(ScoreRepository(db)),
    )
