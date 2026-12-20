"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md

The buildings of the inventory list as the user's grid shows them: the agent can be asked to look at only those. The grid sends
what it sends to filter the list (its AG Grid filters, and the buildings its labels and an earlier answer keep or leave out),
and SEED applies them to the buildings the user may see, with the same filtering as the list, so that it never trusts the grid
with what the user may see.
"""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field

from django.core.exceptions import ValidationError
from django.db.utils import DataError

from seed.utils.search import FilterError
from seed.utils.v4.inventory_filter import InventoryFilter

MAX_IDS = 200_000  # buildings a grid can name, as the list of a large organization can leave out or keep most of them


class ListError(ValueError):
    """A list that the grid described wrongly, or filters that fail; the message is shown to the user"""


@dataclass(frozen=True)
class ListScope:
    filters: Mapping = field(default_factory=dict)  # AG Grid filter models, by `{column_name}_{id}` or access level name
    include_view_ids: tuple[int, ...] | None = None  # only these buildings, or any if none
    exclude_view_ids: tuple[int, ...] = ()

    @classmethod
    def parse(cls, raw) -> "ListScope | None":
        """The scope a request describes, or None if it leaves every building; raises ListError for a wrong description"""
        if raw is None:
            return None
        if not isinstance(raw, Mapping):
            raise ListError("The list must be an object.")
        filters = raw.get("filters") or {}
        if not isinstance(filters, Mapping):
            raise ListError("The list's filters must be an object.")
        include, exclude = (cls.ids(raw.get(name), name) for name in ("include_view_ids", "exclude_view_ids"))
        if not (filters or include or exclude):
            return None
        return cls(dict(filters), include or None, exclude or ())

    @staticmethod
    def ids(value, name: str) -> tuple[int, ...]:
        if value is None:
            return ()
        if (
            not isinstance(value, list)
            or len(value) > MAX_IDS
            or not all(isinstance(item, int) and not isinstance(item, bool) for item in value)
        ):
            raise ListError(f"The list's {name} must be up to {MAX_IDS:,} ids.")
        return tuple(value)

    @property
    def key(self) -> str:
        """What tells one scope from another, for what is kept for a while"""
        text = json.dumps([self.filters, self.include_view_ids, self.exclude_view_ids], sort_keys=True, default=str)
        return hashlib.sha256(text.encode()).hexdigest()[:16]

    @property
    def names_buildings(self) -> bool:
        """Whether buildings are named, which no filter model can say"""
        return self.include_view_ids is not None or bool(self.exclude_view_ids)

    def narrow(self, views, organization, columns: list[dict]):
        """
        The property views among `views` that the list shows. They are the ids of the matches, not the matches, so that a
        filter on related tax lots does not count a building once for each of them. Raises ListError for filters that fail.
        """
        if self.filters:
            try:
                filters, annotations = InventoryFilter.filters_to_q(
                    self.filters, columns, "property", organization.access_level_names, organization
                )
                views = views.filter(id__in=views.annotate(**annotations).filter(filters).values("id"))
            except FilterError as exc:
                raise ListError(str(exc)) from exc
            except (TypeError, ValueError, ValidationError, DataError) as exc:
                raise ListError(f"The list's filters don't fit the columns' data types: {exc}"[:300]) from exc
        if self.include_view_ids is not None:
            views = views.filter(id__in=self.include_view_ids)
        if self.exclude_view_ids:
            views = views.exclude(id__in=self.exclude_view_ids)
        return views


def combined_model(listed: Mapping, found: Mapping) -> dict | None:
    """
    One filter model for the grid's filters and an answer's, so that the grid shows both. A column that both filter gets both
    of its conditions, if each is one: None if the grid could not show them.
    """
    model = dict(listed)
    for name, condition in found.items():
        if name not in model:
            model[name] = condition
            continue
        both = [model[name], condition]
        if not all(isinstance(item, Mapping) and "conditions" not in item for item in both):
            return None
        if both[0].get("filterType") != both[1].get("filterType"):
            return None
        model[name] = {"filterType": both[0].get("filterType"), "operator": "AND", "conditions": both}
    return model
