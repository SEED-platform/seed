"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

from datetime import date, datetime, time, timedelta

from dateutil.relativedelta import relativedelta
from django.db import models
from django.utils import timezone

from seed.landing.models import SEEDUser as User
from seed.lib.superperms.orgs.models import Organization


class Cycle(models.Model):
    # A cycle is meant to be a year. Shorter ones (days to months) and longer ones (some end decades out) are read as one
    MIN_YEAR_DAYS = 300
    MAX_YEAR_DAYS = 400
    FIRST_YEAR = "first year"
    CALENDAR_YEAR = "calendar year"

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="cycles", blank=True, null=True)
    user = models.ForeignKey(User, on_delete=models.CASCADE, blank=True, null=True)
    name = models.CharField(max_length=255)
    start = models.DateField()
    end = models.DateField()
    created = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Cycle - {self.name}"

    class Meta:
        ordering = ["-created"]
        get_latest_by = "created"

    def bounds(self) -> tuple[datetime, datetime]:
        """The cycle's first instant and the instant after its last day (its end date is inclusive), in the current time zone"""
        zone = timezone.get_current_timezone()
        return (
            datetime.combine(self.start, time.min, tzinfo=zone),
            datetime.combine(self.end + timedelta(days=1), time.min, tzinfo=zone),
        )

    def year_window(self) -> tuple[datetime, datetime, str]:
        """
        A year to read the cycle as, and which: the cycle itself when it is about a year long (""), its first year when it is
        longer (FIRST_YEAR), else the calendar year it begins in (CALENDAR_YEAR)
        """
        start, end = self.bounds()
        days = (end - start).days
        if days > self.MAX_YEAR_DAYS:
            return start, start + relativedelta(years=1), self.FIRST_YEAR
        if days < self.MIN_YEAR_DAYS:
            year = start.replace(month=1, day=1)
            return year, year + relativedelta(years=1), self.CALENDAR_YEAR
        return start, end, ""

    @classmethod
    def get_or_create_default(cls, organization):
        existing = Cycle.objects.filter(organization=organization).first()
        if existing:
            return existing

        year = date.today().year - 1
        return Cycle.objects.create(
            name=f"{year} Calendar Year",
            organization=organization,
            start=datetime(year, 1, 1, tzinfo=timezone.get_current_timezone()),
            end=datetime(year + 1, 1, 1, tzinfo=timezone.get_current_timezone()),
        )
