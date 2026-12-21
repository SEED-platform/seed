"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import os
import zipfile
from tempfile import NamedTemporaryFile

from django.core.files.uploadedfile import InMemoryUploadedFile
from django.http import JsonResponse
from django.utils.decorators import method_decorator
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import serializers, status
from rest_framework.parsers import MultiPartParser

from seed.lib.superperms.orgs.decorators import has_perm
from seed.lib.superperms.orgs.models import AccessLevelInstance
from seed.models import BuildingFile, Cycle
from seed.serializers.building_file import BuildingFileSerializer
from seed.serializers.properties import PropertyViewAsStateSerializer
from seed.utils.api_schema import AutoSchemaHelper
from seed.utils.viewsets import SEEDOrgReadOnlyModelViewSet
from seed.utils.xml import open_zip, read_zip_member, zip_xml_members


@extend_schema_view(
    list=extend_schema(parameters=[AutoSchemaHelper.query_org_id_field()]),
    retrieve=extend_schema(parameters=[AutoSchemaHelper.query_org_id_field()]),
)
@method_decorator([has_perm("requires_viewer")], name="list")
@method_decorator([has_perm("requires_viewer")], name="retrieve")
class BuildingFileViewSet(SEEDOrgReadOnlyModelViewSet):
    model = BuildingFile
    orgfilter = "property_state__organization"
    parser_classes = (MultiPartParser,)
    pagination_class = None

    def get_queryset(self):
        if hasattr(self.request, "access_level_instance_id"):
            access_level_instance = AccessLevelInstance.objects.get(pk=self.request.access_level_instance_id)
            # a state can be shared by several views (e.g., of a property in several cycles), which would otherwise
            # duplicate its files (and make retrieving one fail)
            return BuildingFile.objects.filter(
                property_state__organization_id=self.get_organization(self.request),
                property_state__propertyview__property__access_level_instance__lft__gte=access_level_instance.lft,
                property_state__propertyview__property__access_level_instance__rgt__lte=access_level_instance.rgt,
            ).distinct()

        else:
            return BuildingFile.objects.none()

    def get_serializer_class(self):
        if self.action == "create":
            # pass "empty" serializer for Swagger page
            return serializers.Serializer
        return BuildingFileSerializer

    @extend_schema(
        parameters=[
            AutoSchemaHelper.query_org_id_field(),
            AutoSchemaHelper.query_integer_field("cycle_id", required=True, description="Cycle to upload to"),
        ],
        request=AutoSchemaHelper.multipart_body(
            {"file": "file", "file_type": ((BuildingFile.BUILDINGSYNC, "BuildingSync"), (BuildingFile.HPXML, "HPXML"))},
            required=["file", "file_type"],
            description="- file: XML file (or a .zip of XML files) to upload\n- file_type: Type of the file(s)",
        ),
        responses={
            200: AutoSchemaHelper.schema_factory(
                {
                    "success": "boolean",
                    "status": "string",
                    "message": {"warnings": ["string"]},
                    "data": {"property_view": "object"},
                },
                description="`data.property_view` is the created or updated PropertyView, including its state",
            )
        },
    )
    @method_decorator(
        [
            has_perm("can_modify_data"),
        ]
    )
    def create(self, request):
        """
        Create a new property from a building file
        """
        access_level_instance = AccessLevelInstance.objects.get(pk=self.request.access_level_instance_id)

        if "file" not in request.FILES:
            return JsonResponse({"success": False, "message": "Must pass file in as a Multipart/Form post"})

        the_file = request.data["file"]
        # reject unprocessable types before the file is stored
        file_type = BuildingFile.str_to_file_type(request.data.get("file_type"))
        if file_type not in BuildingFile.BUILDING_FILE_PARSERS:
            return JsonResponse(
                {"success": False, "status": "error", "message": {"errors": ["file_type must be BuildingSync or HPXML"], "warnings": []}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        organization_id = self.get_organization(self.request)
        cycle = request.query_params.get("cycle_id", None)

        if not cycle:
            return JsonResponse({"success": False, "message": "Cycle ID is not defined"})
        else:
            try:
                cycle = Cycle.objects.filter(pk=cycle, organization_id=organization_id).first()
            except ValueError:
                return JsonResponse({"success": False, "message": "Cycle ID must be an integer"}, status=status.HTTP_400_BAD_REQUEST)
            if cycle is None:
                return JsonResponse({"success": False, "message": "Cycle does not exist"}, status=status.HTTP_400_BAD_REQUEST)

        # figure out if file is xml or zip
        the_filename = the_file._get_name()
        _tmp_filename, file_extension = os.path.splitext(the_filename)
        # initialize
        p_status = True
        property_state = True
        messages = {"errors": [], "warnings": []}

        if file_extension == ".zip":
            # ZIP FILE, extract and process the XML files one by one
            try:
                with open_zip(the_file) as openzip:
                    for f in zip_xml_members(openzip):
                        with NamedTemporaryFile() as data_file:
                            data_file.write(read_zip_member(openzip, f))
                            data_file.seek(0)
                            size = os.path.getsize(data_file.name)
                            content_type = "text/xml"

                            a_file = InMemoryUploadedFile(data_file, "data_file", f.filename, content_type, size, charset=None)

                            building_file = BuildingFile.objects.create(
                                file=a_file,
                                filename=f.filename,
                                file_type=file_type,
                            )

                        p_status_tmp, property_state_tmp, property_view, messages_tmp = building_file.process(
                            organization_id, cycle, access_level_instance=access_level_instance
                        )

                        # append errors to overall messages
                        for i in messages_tmp["errors"]:
                            messages["errors"].append(f.filename + ": " + i)
                        for i in messages_tmp["warnings"]:
                            messages["warnings"].append(f.filename + ": " + i)

                        if not p_status_tmp:
                            # capture error
                            p_status = p_status_tmp
                        else:
                            # capture a real property_state (not None)
                            property_state = property_state_tmp
            except zipfile.BadZipFile as e:
                return JsonResponse(
                    {"success": False, "status": "error", "message": {"errors": [str(e)], "warnings": []}},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        else:
            # just an XML
            building_file = BuildingFile.objects.create(
                file=the_file,
                filename=the_file.name,
                file_type=file_type,
            )

            p_status, property_state, property_view, messages = building_file.process(
                organization_id, cycle, access_level_instance=access_level_instance
            )

        if p_status and property_state:
            if len(messages["warnings"]) > 0:
                return JsonResponse(
                    {
                        "success": True,
                        "status": "success",
                        "message": {"warnings": messages["warnings"]},
                        "data": {
                            "property_view": PropertyViewAsStateSerializer(property_view).data,
                            # 'property_state': PropertyStateWritableSerializer(property_state).data,
                        },
                    }
                )
            else:
                return JsonResponse(
                    {
                        "success": True,
                        "status": "success",
                        "message": {"warnings": []},
                        "data": {
                            "property_view": PropertyViewAsStateSerializer(property_view).data,
                            # 'property_state': PropertyStateWritableSerializer(property_state).data,
                        },
                    }
                )
        else:
            return JsonResponse({"success": False, "status": "error", "message": messages}, status=status.HTTP_400_BAD_REQUEST)
