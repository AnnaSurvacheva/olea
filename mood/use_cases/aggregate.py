from dataclasses import dataclass
from datetime import date

from mood.domain.log import MAX_MOOD, MIN_MOOD, InvalidMoodPeriod
from mood.domain.repositories import MoodRepository


@dataclass(frozen=True)
class MoodAggregate:
    start_date: date
    end_date: date
    count: int
    average: float | None
    distribution: dict[int, int]


class AggregateMood:
    def __init__(self, repository: MoodRepository) -> None:
        self.repository = repository

    @staticmethod
    def validate_period(start: date, end: date) -> None:
        if not 0 <= (end - start).days < 366:
            raise InvalidMoodPeriod("Use an ordered date range of at most 366 days")

    async def execute(self, user_id: int, start: date, end: date) -> MoodAggregate:
        self.validate_period(start, end)
        scores = await self.repository.count_scores(user_id, start, end)
        distribution = {
            score: scores.get(score, 0) for score in range(MIN_MOOD, MAX_MOOD + 1)
        }
        count = sum(distribution.values())
        total = sum(score * amount for score, amount in distribution.items())
        return MoodAggregate(
            start, end, count, round(total / count, 2) if count else None, distribution
        )
