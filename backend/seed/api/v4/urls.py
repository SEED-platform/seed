"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

from django.urls import include, path
from rest_framework import routers

from seed.views.v4.agent import AgentViewSet
from seed.views.v4.agent_knowledge import AgentKnowledgeViewSet
from seed.views.v4.goals import GoalViewSet
from seed.views.v4.organization_users import OrganizationUserViewSet
from seed.views.v4.property import PropertyViewSet
from seed.views.v4.taxlot_properties import TaxLotPropertyViewSet

api_v4_router = routers.DefaultRouter()
api_v4_router.register(r"agent", AgentViewSet, basename="agent")
api_v4_router.register(r"agent", AgentKnowledgeViewSet, basename="agent-knowledge")
api_v4_router.register(r"goals", GoalViewSet, basename="goals")
api_v4_router.register(r"organization_users", OrganizationUserViewSet, basename="organization_users")
api_v4_router.register(r"properties", PropertyViewSet, basename="properties")
api_v4_router.register(r"tax_lot_properties", TaxLotPropertyViewSet, basename="tax_lot_properties")


urlpatterns = [
    path("", include(api_v4_router.urls)),
]
