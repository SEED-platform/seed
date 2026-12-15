"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

from django.http import JsonResponse
from django.utils.decorators import method_decorator
from drf_spectacular.utils import extend_schema
from rest_framework import viewsets
from rest_framework.decorators import action

from seed.decorators import ajax_request
from seed.serializers.users import UserColorSchemeSerializer
from seed.utils.api import api_endpoint


class UserViewSet(viewsets.ViewSet):
    @extend_schema(request=UserColorSchemeSerializer, responses={200: UserColorSchemeSerializer})
    @method_decorator(
        [
            api_endpoint,
            ajax_request,
        ]
    )
    @action(detail=False, methods=["PUT"], url_path="current/color_scheme")
    def color_scheme(self, request):
        """
        Sets the current user's color scheme, which applies to all of their organizations
        """
        serializer = UserColorSchemeSerializer(request.user, data=request.data)
        if not serializer.is_valid():
            return JsonResponse({"status": "error", "message": serializer.errors}, status=400)
        # Save only this field so that other changes made to the user at the same time aren't undone
        request.user.color_scheme = serializer.validated_data["color_scheme"]
        request.user.save(update_fields=["color_scheme"])
        return JsonResponse(serializer.data)
