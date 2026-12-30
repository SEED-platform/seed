"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import json
import logging
from datetime import UTC, datetime, timedelta
from io import BytesIO
from itertools import pairwise
from os import path
from unittest.mock import patch
from zipfile import ZipFile
from zoneinfo import ZoneInfo

import polling
import pytest
import requests
import responses
from django.core.files.base import ContentFile
from django.db.models import Q
from django.test import TestCase, override_settings
from django.utils.timezone import make_aware
from lxml import etree
from quantityfield.units import ureg
from requests import Response
from responses import matchers

from config.settings.common import BASE_DIR, TIME_ZONE
from seed.analysis_pipelines.better.buildingsync import _build_better_input
from seed.analysis_pipelines.better.client import BETTERClient
from seed.analysis_pipelines.better.pipeline import (
    BETTERPipeline,
    _prepare_all_properties,
    _process_results,
    _start_analysis,
    get_meter_readings,
)
from seed.analysis_pipelines.bsyncr import PREMISES_ID_NAME, BsyncrPipeline, _build_bsyncr_input, _parse_analysis_property_view_id
from seed.analysis_pipelines.eeej import _get_data_for_census_tract_fetch, _get_eeej_indicators, _get_location
from seed.analysis_pipelines.eui import (
    ERROR_INVALID_GROSS_FLOOR_AREA,
    ERROR_INVALID_METER_READINGS,
    EUI_ANALYSIS_MESSAGES,
    TIME_PERIOD,
    _calculate_eui,
    _get_valid_meters,
)
from seed.analysis_pipelines.pipeline import (
    AnalysisPipeline,
    AnalysisPipelineError,
    analysis_pipeline_task,
    task_create_analysis_property_views,
)
from seed.analysis_pipelines.utils import SimpleMeterReading
from seed.building_sync.building_sync import BuildingSync
from seed.building_sync.mappings import NAMESPACES
from seed.landing.models import SEEDUser as User
from seed.models import (
    Analysis,
    AnalysisInputFile,
    AnalysisMessage,
    AnalysisOutputFile,
    AnalysisPropertyView,
    Column,
    Meter,
    MeterReading,
    PropertyView,
)
from seed.test_helpers.fake import (
    FakeAnalysisFactory,
    FakeAnalysisPropertyViewFactory,
    FakeCycleFactory,
    FakePropertyFactory,
    FakePropertyStateFactory,
    FakePropertyViewFactory,
)
from seed.utils.encrypt import encrypt_secret
from seed.utils.organizations import create_organization

logger = logging.getLogger(__name__)


class MockPipeline(AnalysisPipeline):
    def _prepare_analysis(self, property_view_ids, start_analysis):
        analysis = Analysis.objects.get(id=self._analysis_id)
        analysis.status = Analysis.READY
        analysis.save()

    def _start_analysis(self):
        analysis = Analysis.objects.get(id=self._analysis_id)
        analysis.status = Analysis.RUNNING
        analysis.save()


class MockCeleryTask:
    def __init__(self):
        self.request = self.Request()

    class Request:
        def __init__(self):
            self.chain = [1, 2, 3]
            self.callbacks = [1, 2, 3]


class TestAnalysisPipeline(TestCase):
    def setUp(self):
        user_details = {
            "username": "test_user@demo.com",
            "password": "test_pass",
            "email": "test_user@demo.com",
            "first_name": "Test",
            "last_name": "User",
        }
        self.user = User.objects.create_user(**user_details)
        self.org, _, _ = create_organization(self.user)
        self.analysis = FakeAnalysisFactory(organization=self.org, user=self.user).get_analysis()

    def test_all_analysis_pipeline_tasks_are_wrapped_with_analysis_pipeline_task_decorator(self):
        from inspect import getmembers

        from celery import Task

        from seed.analysis_pipelines import tasks

        def is_celery_task(v):
            return isinstance(v, Task)

        celery_tasks = getmembers(tasks, is_celery_task)
        for _, celery_task in celery_tasks:
            self.assertTrue(
                hasattr(celery_task.__wrapped__, "_is_analysis_pipeline_task"),
                f"Function {celery_task.__wrapped__} must be wrapped by analysis_pipelines.pipeline.analysis_pipeline_task",
            )

    def test_prepare_analysis_raises_exception_when_analysis_status_indicates_already_prepared(self):
        # Setup
        # set status as already running, which should prevent the analysis from
        # starting preparation (this could be any status that's not PENDING_CREATION)
        self.analysis.status = Analysis.RUNNING
        self.analysis.save()
        pipeline = MockPipeline(self.analysis.id)

        # Act / Assert
        # shouldn't matter what values are passed for property_view_ids
        with pytest.raises(AnalysisPipelineError) as context:
            pipeline.prepare_analysis([1, 2, 3])

        self.assertTrue("Analysis has already been prepared or is currently being prepared" in str(context.value))

        # the status should not have changed
        self.analysis.refresh_from_db()
        self.assertEqual(Analysis.RUNNING, self.analysis.status)

    def test_prepare_analysis_is_successful_when_analysis_status_is_valid(self):
        # Setup
        self.assertEqual(self.analysis.status, Analysis.PENDING_CREATION)
        pipeline = MockPipeline(self.analysis.id)

        # Act
        # shouldn't matter what values are passed for property_view_ids
        # The MockPipeline should just set the status to READY
        pipeline.prepare_analysis([1, 2, 3])

        # Assert
        self.analysis.refresh_from_db()
        self.assertEqual(Analysis.READY, self.analysis.status)

    def test_start_analysis_is_successful_when_analysis_status_is_ready(self):
        # Setup
        self.analysis.status = Analysis.READY
        self.analysis.save()
        pipeline = MockPipeline(self.analysis.id)

        # Act
        pipeline.start_analysis()

        # Assert
        self.analysis.refresh_from_db()
        self.assertEqual(Analysis.RUNNING, self.analysis.status)

    def test_start_analysis_raises_exception_when_analysis_status_isnt_ready(self):
        # Setup
        self.analysis.status = Analysis.CREATING
        self.analysis.save()
        pipeline = MockPipeline(self.analysis.id)

        # Act
        with pytest.raises(AnalysisPipelineError) as context:
            pipeline.start_analysis()

        # Assert
        self.assertTrue("Analysis cannot be started" in str(context.value))
        # the status should not have changed
        self.analysis.refresh_from_db()
        self.assertEqual(Analysis.CREATING, self.analysis.status)

    @override_settings(SEED_BETTER_ENABLED=False)
    def test_better_task_does_not_contact_service_when_disabled(self):
        from seed.analysis_pipelines.better.pipeline import _start_analysis

        self.analysis.service = Analysis.BETTER
        self.analysis.status = Analysis.QUEUED
        self.analysis.save()

        with (
            patch("seed.analysis_pipelines.better.pipeline.BETTERClient") as client,
            pytest.raises(AnalysisPipelineError, match="BETTER is disabled"),
        ):
            _start_analysis.run(self.analysis.id)

        client.assert_not_called()
        self.analysis.refresh_from_db()
        self.assertEqual(Analysis.FAILED, self.analysis.status)

    def test_better_prepare_uses_the_decrypted_api_key(self):
        self.org.better_analysis_api_key = encrypt_secret("better-key")
        self.org.save()
        self.analysis.service = Analysis.BETTER
        self.analysis.status = Analysis.CREATING
        self.analysis.save()

        with patch("seed.analysis_pipelines.better.pipeline.BETTERClient") as client:
            client.return_value.token_is_valid.return_value = (False, "invalid token")
            with pytest.raises(AnalysisPipelineError, match="invalid token"):
                BETTERPipeline(self.analysis.id)._prepare_analysis([])

        client.assert_called_once_with("better-key")

    def test_better_prepare_fails_when_the_api_key_cannot_be_decrypted(self):
        with override_settings(SECRET_KEY="another-secret-key"):
            self.org.better_analysis_api_key = encrypt_secret("better-key")
        self.org.save()
        self.analysis.service = Analysis.BETTER
        self.analysis.status = Analysis.CREATING
        self.analysis.save()

        with (
            patch("seed.analysis_pipelines.better.pipeline.BETTERClient") as client,
            pytest.raises(AnalysisPipelineError, match="can't be decrypted"),
        ):
            BETTERPipeline(self.analysis.id)._prepare_analysis([])

        client.assert_not_called()
        self.analysis.refresh_from_db()
        self.assertEqual(Analysis.FAILED, self.analysis.status)

    @override_settings(SEED_BETTER_ENABLED=True)
    def test_better_task_uses_the_decrypted_api_key(self):
        from seed.analysis_pipelines.better.pipeline import _start_analysis

        self.org.better_analysis_api_key = encrypt_secret("better-key")
        self.org.save()
        self.analysis.service = Analysis.BETTER
        self.analysis.status = Analysis.QUEUED
        self.analysis.save()

        # stop the task once the client is created
        with (
            patch("seed.analysis_pipelines.better.pipeline.BETTERClient", side_effect=RuntimeError("stop")) as client,
            pytest.raises(RuntimeError, match="stop"),
        ):
            _start_analysis.run(self.analysis.id)

        client.assert_called_once_with("better-key")

    @override_settings(SEED_BETTER_ENABLED=True)
    def test_better_task_fails_when_the_api_key_cannot_be_decrypted(self):
        from seed.analysis_pipelines.better.pipeline import _start_analysis

        with override_settings(SECRET_KEY="another-secret-key"):
            self.org.better_analysis_api_key = encrypt_secret("better-key")
        self.org.save()
        self.analysis.service = Analysis.BETTER
        self.analysis.status = Analysis.QUEUED
        self.analysis.save()

        with patch("seed.analysis_pipelines.better.pipeline.BETTERClient") as client:
            _start_analysis.run(self.analysis.id)

        client.assert_not_called()
        self.analysis.refresh_from_db()
        self.assertEqual(Analysis.FAILED, self.analysis.status)
        self.assertIn("can't be decrypted", AnalysisMessage.objects.get(analysis=self.analysis).user_message)

    def test_fail_sets_status_to_failed_when_not_already_in_terminal_state(self):
        # Setup
        pipeline = MockPipeline(self.analysis.id)
        failure_message = "Bad"

        logger = logging.getLogger("test-logger")

        # Act
        pipeline.fail(failure_message, logger)

        # Assert
        self.analysis.refresh_from_db()
        self.assertEqual(Analysis.FAILED, self.analysis.status)
        # a message linked to the analysis should have been created as well
        message = AnalysisMessage.objects.get(analysis=self.analysis)
        self.assertTrue(failure_message in message.user_message)

    def test_fail_raises_exception_when_analysis_is_already_in_terminal_state(self):
        # Setup
        self.analysis.status = Analysis.COMPLETED
        self.analysis.save()
        pipeline = MockPipeline(self.analysis.id)

        logger = logging.getLogger("test-logger")

        # Act
        with pytest.raises(AnalysisPipelineError) as context:
            pipeline.fail("Double plus ungood", logger)

        # Assert
        self.assertTrue("Analysis is already in a terminal state" in str(context.value))
        # the status should not have changed
        self.analysis.refresh_from_db()
        self.assertEqual(Analysis.COMPLETED, self.analysis.status)

    def test_stop_sets_status_to_stopped_when_not_in_terminal_state(self):
        # Setup
        self.analysis.status = Analysis.RUNNING
        self.analysis.save()
        pipeline = MockPipeline(self.analysis.id)

        # Act
        pipeline.stop()

        # Assert
        self.analysis.refresh_from_db()
        self.assertEqual(Analysis.STOPPED, self.analysis.status)

    def test_stop_does_not_change_status_if_already_in_terminal_state(self):
        # Setup
        self.analysis.status = Analysis.FAILED
        self.analysis.save()
        pipeline = MockPipeline(self.analysis.id)

        # Act
        pipeline.stop()

        # Assert
        self.analysis.refresh_from_db()
        self.assertEqual(Analysis.FAILED, self.analysis.status)

    def test_task_create_analysis_property_views_creates_messages_for_failed_property_views(self):
        # Setup
        property_view = FakePropertyViewFactory(organization=self.org, user=self.user).get_property_view()
        bogus_property_view_id = -1
        property_view_ids = [bogus_property_view_id, property_view.id]

        # Act
        task_create_analysis_property_views(self.analysis.id, property_view_ids)

        # Assert
        # a message for the bad property view should have been created
        message = AnalysisMessage.objects.get(analysis=self.analysis)
        self.assertTrue(f"Failed to copy property data for PropertyView ID {bogus_property_view_id}" in message.user_message)

    def test_analysis_pipeline_task_calls_decorated_function_when_status_is_as_expected(self):
        # Setup
        @analysis_pipeline_task(Analysis.RUNNING)
        def my_func(self, analysis_id):
            return "I did work"

        self.analysis.status = Analysis.RUNNING
        self.analysis.save()

        # Act
        res = my_func(MockCeleryTask(), self.analysis.id)

        # Assert
        self.assertEqual("I did work", res)

    def test_analysis_pipeline_task_works_when_decorated_func_called_with_kwargs(self):
        # Setup
        @analysis_pipeline_task(Analysis.RUNNING)
        def my_func(self, analysis_id):
            return "I did work"

        self.analysis.status = Analysis.RUNNING
        self.analysis.save()

        # Act
        res = my_func(MockCeleryTask(), analysis_id=self.analysis.id)

        # Assert
        self.assertEqual("I did work", res)

    def test_analysis_pipeline_task_works_when_decorated_func_has_multiple_args(self):
        # Setup
        @analysis_pipeline_task(Analysis.RUNNING)
        def my_func(self, my_param_1, my_param_2, analysis_id, my_param_3):
            return "I did work"

        self.analysis.status = Analysis.RUNNING
        self.analysis.save()

        # Act
        res = my_func(MockCeleryTask(), -1, -1, self.analysis.id, -1)

        # Assert
        self.assertEqual("I did work", res)

    def test_analysis_pipeline_task_raises_exception_when_analysis_status_is_not_as_expected_and_was_not_stopped(self):
        # Setup
        expected_status = Analysis.RUNNING

        @analysis_pipeline_task(expected_status)
        def my_func(self, analysis_id):
            return "I did work"

        # set status to something unexpected
        self.analysis.status = Analysis.QUEUED
        self.analysis.save()

        # Act/Assert
        with pytest.raises(AnalysisPipelineError) as context:
            my_func(MockCeleryTask(), self.analysis.id)

        self.assertIn(f"expected analysis status to be {expected_status}", str(context.value))

    def test_analysis_pipeline_task_stops_task_chain_when_analysis_status_is_stopped(self):
        # Setup
        expected_status = Analysis.RUNNING

        @analysis_pipeline_task(expected_status)
        def my_func(self, analysis_id):
            return "I did work"

        # set status to stopped
        self.analysis.status = Analysis.STOPPED
        self.analysis.save()

        my_task = MockCeleryTask()

        # Act
        result = my_func(my_task, self.analysis.id)

        # Assert
        # it should not run the task
        self.assertEqual(None, result)
        # it should have updated the celery task to stop the chain
        self.assertEqual(None, my_task.request.chain)
        self.assertEqual(None, my_task.request.callbacks)

    def test_analysis_pipeline_task_drops_exceptions_when_analysis_doesnt_exist(self):
        """tests that it swallows exceptions caused by someone else deleting the analysis"""
        # Setup
        analysis_status = Analysis.RUNNING
        self.analysis.status = analysis_status
        self.analysis.save()

        @analysis_pipeline_task(analysis_status)
        def my_func(self, analysis_id):
            # pretend like someone else deleted the analysis... ok? it would function the same way, async is hard
            Analysis.objects.get(id=analysis_id).delete()

            # .get raises an exception when the object doesn't exist
            return Analysis.objects.get(id=analysis_id)

        my_task = MockCeleryTask()

        # Act
        # no exception should be raised b/c the analysis doesn't exist
        result = my_func(my_task, self.analysis.id)

        # Assert
        # it should have returned None b/c the task failed
        self.assertEqual(None, result)
        # it should have updated the celery task to stop the chain
        self.assertEqual(None, my_task.request.chain)
        self.assertEqual(None, my_task.request.callbacks)

    def test_analysis_pipeline_task_skips_task_when_analysis_doesnt_exist(self):
        """tests that it doesn't run the task and stops the chain when the analysis doesn't exist before starting the task"""
        # Setup
        # delete the analysis before running the task
        analysis_id = self.analysis.id
        self.analysis.delete()

        @analysis_pipeline_task(Analysis.RUNNING)
        def my_func(self, analysis_id):
            return "I did work"

        my_task = MockCeleryTask()

        # Act
        # no exception should be raised b/c the analysis doesn't exist
        result = my_func(my_task, analysis_id)

        # Assert
        # it should have returned None b/c the task wasn't run
        self.assertEqual(None, result)
        # it should have updated the celery task to stop the chain
        self.assertEqual(None, my_task.request.chain)
        self.assertEqual(None, my_task.request.callbacks)

    def test_analysis_pipeline_task_raises_uncaught_exceptions_when_analysis_exists_and_not_in_terminal_state(self):
        """tests that it raises exceptions when the analysis still exists and it's NOT already in a terminal state

        This would be the case for unhandled/unexpected errors
        """
        # Setup
        exception_message = "Something Very Bad"
        analysis_status = Analysis.RUNNING  # set status to a non-terminal state
        self.analysis.status = analysis_status
        self.analysis.save()

        # this func will raise some unexpected error
        @analysis_pipeline_task(analysis_status)
        def my_func(self, analysis_id):
            raise RuntimeError(exception_message)

        my_task = MockCeleryTask()

        # Act
        with pytest.raises(Exception) as context:  # noqa: PT011
            my_func(my_task, self.analysis.id)

        # Assert
        # it should have re-raised the exception
        self.assertIn(exception_message, str(context.value))
        self.analysis.refresh_from_db()
        # it should have failed the analysis and created a message
        self.assertEqual(Analysis.FAILED, self.analysis.status)
        messages = AnalysisMessage.objects.filter(analysis=self.analysis)
        self.assertTrue(messages.exists())

    def test_analysis_pipeline_task_does_not_raise_uncaught_exceptions_when_analysis_exists_and_in_terminal_state(self):
        """tests that it does _not_ raise exceptions when the analysis still exists and it's already in a terminal state"""
        # Setup
        exception_message = "Something Very Bad"
        analysis_status = Analysis.STOPPED  # set status to a terminal state!
        self.analysis.status = analysis_status
        self.analysis.save()

        # this func will raise some unexpected error
        @analysis_pipeline_task(analysis_status)
        def my_func(self, analysis_id):
            raise RuntimeError(exception_message)

        my_task = MockCeleryTask()

        # Act
        # it will not raise an exception
        my_func(my_task, self.analysis.id)

        # Assert
        # it should not change the analysis status
        self.assertEqual(analysis_status, self.analysis.status)
        # it should not create new messages
        messages = AnalysisMessage.objects.filter(analysis=self.analysis)
        self.assertEqual(0, messages.count())


# override the BSYNCR_SERVER_HOST b/c otherwise the pipeline will not run (doesn't have to be valid b/c we mock requests)
@override_settings(BSYNCR_SERVER_HOST="bogus.host.com")
class TestBsyncrPipeline(TestCase):
    def setUp(self):
        user_details = {
            "username": "test_user@demo.com",
            "password": "test_pass",
            "email": "test_user@demo.com",
            "first_name": "Test",
            "last_name": "User",
        }
        self.user = User.objects.create_user(**user_details)
        self.org, _, _ = create_organization(self.user)

        property_state = FakePropertyStateFactory(organization=self.org).get_property_state(
            # fields required for analysis
            latitude=39.76550841416409,
            longitude=-104.97855661401148,
        )
        self.analysis_property_view = FakeAnalysisPropertyViewFactory(organization=self.org, user=self.user).get_analysis_property_view(
            property_state=property_state,
            # analysis args
            name="Quite neat",
            service=Analysis.BSYNCR,
        )

        self.meter = Meter.objects.create(
            property=self.analysis_property_view.property,
            source=Meter.PORTFOLIO_MANAGER,
            source_id="Source ID",
            type=Meter.ELECTRICITY_GRID,
        )
        tz_obj = ZoneInfo(TIME_ZONE)
        self.meter_reading = MeterReading.objects.create(
            meter=self.meter,
            start_time=make_aware(datetime(2018, 1, 1, 0, 0, 0), timezone=tz_obj),
            end_time=make_aware(datetime(2018, 1, 2, 0, 0, 0), timezone=tz_obj),
            reading=12345,
            source_unit="kWh",
            conversion_factor=1.00,
        )

        #
        # Setup more properties with linked meters with 12 valid meter readings.
        # These properties, unmodified, should successfully run through the bsyncr pipeline
        #
        property_view_factory = FakePropertyViewFactory(organization=self.org)
        self.good_property_views = []
        self.num_good_property_views = 3
        for _ in range(self.num_good_property_views):
            pv = property_view_factory.get_property_view(
                # fields required for analysis
                latitude=39.76550841416409,
                longitude=-104.97855661401148,
                # override unitted fields so that hashes are correct
                site_eui=ureg.Quantity(float(property_view_factory.fake.random_int(min=50, max=600)), "kBtu / foot ** 2 / year"),
                gross_floor_area=ureg.Quantity(float(property_view_factory.fake.random_number(digits=6)), "foot ** 2"),
            )
            self.good_property_views.append(pv)

        self.analysis_b = FakeAnalysisFactory(organization=self.org, user=self.user).get_analysis(
            name="Good Analysis", service=Analysis.BSYNCR, configuration={"model_type": "Simple Linear Regression"}
        )

        self.good_meters = []
        for i in range(self.num_good_property_views):
            self.good_meters.append(
                Meter.objects.create(
                    property=self.good_property_views[i].property,
                    source=Meter.PORTFOLIO_MANAGER,
                    source_id="Source ID",
                    type=Meter.ELECTRICITY_GRID,
                )
            )
            tz_obj = ZoneInfo(TIME_ZONE)
            for j in range(1, 13):
                MeterReading.objects.create(
                    meter=self.good_meters[i],
                    start_time=make_aware(datetime(2019, j, 1, 0, 0, 0), timezone=tz_obj),
                    end_time=make_aware(datetime(2019, j, 28, 0, 0, 0), timezone=tz_obj),
                    reading=12345,
                    source_unit="kWh",
                    conversion_factor=1.00,
                )

    def _mock_bsyncr_service_request_factory(self, error_messages=None):
        """Factory for returning a patched _bsyncr_service_request.
        If error_messages is None, it will construct a bsyncr output file for the
        response.

        :param error_messages: list[str], list of error messages to return in response
        """

        def _build_bsyncr_output(file_):
            # copy the example bsyncr output file then update the ID within it
            bsyncr_output_example_file = path.join(BASE_DIR, "seed", "tests", "data", "example-bsyncr-output.xml")
            bsyncr_output_tree = etree.parse(bsyncr_output_example_file)
            id_value_elem = bsyncr_output_tree.xpath(
                f'//auc:PremisesIdentifier[auc:IdentifierCustomName = "{PREMISES_ID_NAME}"]/auc:IdentifierValue', namespaces=NAMESPACES
            )
            analysis_property_view_id = _parse_analysis_property_view_id(file_.path)
            id_value_elem[0].text = str(analysis_property_view_id)

            # zip up the xml and image
            result = BytesIO()
            with ZipFile(result, "w") as zf:
                zf.writestr(zinfo_or_arcname="result.xml", data=etree.tostring(bsyncr_output_tree, pretty_print=True))
                bsyncr_image_path = path.join(BASE_DIR, "seed", "tests", "data", "example-bsyncr-plot.png")
                zf.write(bsyncr_image_path, arcname="plot.png")

            result.seek(0)
            return result

        def _mock_request(file_, model_type):
            # mock the call to _bsyncr_service_request by returning a constructed Response

            # ignore model_type

            the_response = Response()
            if error_messages is not None:
                the_response.status_code = 400
                body_dict = {"errors": [{"detail": msg, "code": "400"} for msg in error_messages]}
                the_response._content = json.dumps(body_dict).encode()
            else:
                the_response.status_code = 200
                the_response.raw = _build_bsyncr_output(file_)

            return the_response

        return _mock_request

    def test_build_bsyncr_input_returns_valid_bsync_document(self):
        # Act
        doc, errors = _build_bsyncr_input(self.analysis_property_view, self.meter)
        tree = etree.parse(BytesIO(doc))

        # Assert
        self.assertEqual(0, len(errors))

        ts_elems = tree.xpath("//auc:TimeSeries", namespaces=NAMESPACES)
        self.assertEqual(self.meter.meter_readings.count(), len(ts_elems))

        # throws exception if document is not valid
        schema = BuildingSync.get_schema(BuildingSync.BUILDINGSYNC_V2_6_0)
        schema.validate(tree)

    def test_build_bsyncr_input_returns_errors_if_state_missing_info(self):
        # Setup
        # remove some required fields
        property_state = self.analysis_property_view.property_state
        property_state.latitude = None
        property_state.longitude = None
        property_state.save()

        # Act
        doc, errors = _build_bsyncr_input(self.analysis_property_view, self.meter)

        # Assert
        self.assertIsNone(doc)
        self.assertEqual(2, len(errors))
        self.assertTrue("Linked PropertyState is missing longitude" in errors)
        self.assertTrue("Linked PropertyState is missing latitude" in errors)

    def test_build_bsyncr_input_returns_error_if_reading_missing_value(self):
        # Setup
        # remove some required fields
        self.meter_reading.reading = None
        self.meter_reading.save()

        # Act
        doc, errors = _build_bsyncr_input(self.analysis_property_view, self.meter)

        # Assert
        self.assertIsNone(doc)
        self.assertEqual(1, len(errors))
        self.assertTrue("has no reading value" in errors[0])

    def test_prepare_analysis_is_successful_when_properly_setup(self):
        # Act
        pipeline = BsyncrPipeline(self.analysis_b.id)
        pipeline.prepare_analysis([pv.id for pv in self.good_property_views])

        # Assert
        self.analysis_b.refresh_from_db()
        self.assertEqual(Analysis.READY, self.analysis_b.status)

        # check an input file was created for each property
        input_files = AnalysisInputFile.objects.filter(analysis=self.analysis_b)
        self.assertEqual(len(self.good_property_views), input_files.count())

        # verify there were no messages
        messages = AnalysisMessage.objects.filter(Q(analysis=self.analysis_b) | Q(analysis_property_view__analysis_id=self.analysis_b))
        self.assertEqual(0, messages.count())

    def test_prepare_analysis_creates_message_for_view_when_no_meter(self):
        # Setup
        # unlink a meter from its property to make the property view Bad
        target_meter = self.good_meters[0]
        original_meter_property_id = target_meter.property.id
        target_meter.property = None
        target_meter.save()

        # Act
        pipeline = BsyncrPipeline(self.analysis_b.id)
        pipeline.prepare_analysis([pv.id for pv in self.good_property_views])

        # Assert
        self.analysis_b.refresh_from_db()
        self.assertEqual(Analysis.READY, self.analysis_b.status)

        # verify a message was linked to the Bad analysis property view
        analysis_property_view = AnalysisPropertyView.objects.get(
            analysis=self.analysis_b,
            property=original_meter_property_id,
        )
        messages = AnalysisMessage.objects.filter(analysis_property_view=analysis_property_view)
        self.assertEqual(1, messages.count())
        self.assertTrue("Property has no linked electricity meters with 12 or more readings" in messages[0].user_message)

    def test_prepare_analysis_fails_when_it_fails_to_make_at_least_one_input_file(self):
        # Setup
        # unlink _all_ meters to the properties, making them all Bad
        for meter in self.good_meters:
            meter.property = None
            meter.save()

        # Act
        pipeline = BsyncrPipeline(self.analysis_b.id)
        property_view_ids = [pv.id for pv in self.good_property_views]

        pipeline.prepare_analysis(property_view_ids)

        # Assert
        self.analysis_b.refresh_from_db()
        self.assertEqual(Analysis.FAILED, self.analysis_b.status)

        # there should be a message for every property, saying it's Bad
        analysis_property_view_ids = AnalysisPropertyView.objects.filter(
            analysis=self.analysis_b,
        ).values_list("id", flat=True)
        messages = AnalysisMessage.objects.filter(analysis_property_view_id__in=analysis_property_view_ids)
        self.assertEqual(len(self.good_property_views), messages.count())

        # there should also be a message at analysis level saying things are Bad
        # because no input files were created
        analysis_message = AnalysisMessage.objects.get(
            analysis=self.analysis_b,
            analysis_property_view=None,
        )
        self.assertEqual("No files were able to be prepared for the analysis", analysis_message.user_message)

    def test_start_analysis_is_successful_when_inputs_are_valid(self):
        # Setup
        # prepare the analysis
        pipeline = BsyncrPipeline(self.analysis_b.id)
        property_view_ids = [pv.id for pv in self.good_property_views]
        pipeline.prepare_analysis(property_view_ids)

        self.analysis_b.refresh_from_db()
        self.assertEqual(Analysis.READY, self.analysis_b.status)

        # Act
        mock_bsyncr_service_request = self._mock_bsyncr_service_request_factory(error_messages=None)
        with patch("seed.analysis_pipelines.bsyncr._bsyncr_service_request", side_effect=mock_bsyncr_service_request):
            pipeline.start_analysis()

        # Assert
        self.analysis_b.refresh_from_db()
        self.assertEqual(Analysis.COMPLETED, self.analysis_b.status)

        # there should be output files
        analysis_property_view = AnalysisPropertyView.objects.filter(analysis=self.analysis_b).first()
        output_files = AnalysisOutputFile.objects.filter(analysis_property_views__id=analysis_property_view.id)
        self.assertEqual(1, output_files.filter(content_type=AnalysisOutputFile.BUILDINGSYNC).count())
        self.assertEqual(1, output_files.filter(content_type=AnalysisOutputFile.IMAGE_PNG).count())

        # there should be no messages
        analysis_messages = AnalysisMessage.objects.filter(analysis=self.analysis_b)
        self.assertEqual(0, analysis_messages.count())

        # each property view should have parsed results stored
        # NOTE: these results won't change because they come from the example bsyncr output file
        expected_parsed_results = {
            "models": [
                {
                    "EndTimestamp": "2013-02-13T00:00:00",
                    "StartTimestamp": "2012-03-13T00:00:00",
                    "DerivedModelInputs": {
                        "ResponseVariable": {
                            "ResponseVariableName": "Electricity",
                            "ResponseVariableUnits": "kWh",
                            "ResponseVariableEndUse": "All end uses",
                        },
                        "IntervalFrequency": "Month",
                        "ExplanatoryVariables": {
                            "ExplanatoryVariable": {
                                "ExplanatoryVariableName": "Drybulb Temperature",
                                "ExplanatoryVariableUnits": "Fahrenheit, F",
                            }
                        },
                    },
                    "DerivedModelPerformance": {
                        "NDBE": "0.00",
                        "NMBE": "0.00",
                        "CVRMSE": "54.48",
                        "RSquared": "0.2",
                    },
                    "DerivedModelCoefficients": {
                        "Guideline14Model": {
                            "Beta1": "0.0730836792337458",
                            "Intercept": "2.62426286471561",
                            "ModelType": "2 parameter simple linear regression",
                        }
                    },
                }
            ]
        }
        analysis_property_views = AnalysisPropertyView.objects.filter(analysis=self.analysis_b)
        for analysis_property_view in analysis_property_views:
            self.assertDictEqual(expected_parsed_results, analysis_property_view.parsed_results)

    def test_start_analysis_fails_when_bsyncr_returns_errors(self):
        # Setup
        # prepare the analysis
        pipeline = BsyncrPipeline(self.analysis_b.id)
        property_view_ids = [pv.id for pv in self.good_property_views]
        pipeline.prepare_analysis(property_view_ids)

        self.analysis_b.refresh_from_db()
        self.assertEqual(Analysis.READY, self.analysis_b.status)

        # Act
        mock_bsyncr_service_request = self._mock_bsyncr_service_request_factory(error_messages=["Something is Bad"])
        with patch("seed.analysis_pipelines.bsyncr._bsyncr_service_request", side_effect=mock_bsyncr_service_request):
            pipeline.start_analysis()

        # Assert
        self.analysis_b.refresh_from_db()
        self.assertEqual(Analysis.FAILED, self.analysis_b.status)

        # there should be a generic analysis message indicating all properties failed
        analysis_generic_message = AnalysisMessage.objects.get(analysis=self.analysis_b, analysis_property_view__isnull=True)
        self.assertEqual("Failed to get results for all properties", analysis_generic_message.user_message)

        # every property should have a linked message with the bsyncr error
        analysis_messages = AnalysisMessage.objects.filter(analysis=self.analysis_b, analysis_property_view__isnull=False)
        self.assertEqual(len(property_view_ids), analysis_messages.count())
        for analysis_message in analysis_messages:
            self.assertTrue("Unexpected error from bsyncr service" in analysis_message.user_message)


class TestBETTERPipeline(TestCase):
    def setUp(self):
        user_details = {
            "username": "test_user@demo.com",
            "password": "test_pass",
            "email": "test_user@demo.com",
            "first_name": "Test",
            "last_name": "User",
        }
        self.user = User.objects.create_user(**user_details)
        self.org, _, _ = create_organization(self.user)

        property_state = FakePropertyStateFactory(organization=self.org).get_property_state(
            # fields required for analysis
            property_name="test",
            postal_code="1234",
            property_type="Office",
            city="Golden",
            gross_floor_area=ureg.Quantity(float(10000), "foot ** 2"),
        )
        self.analysis_property_view = FakeAnalysisPropertyViewFactory(organization=self.org, user=self.user).get_analysis_property_view(
            property_state=property_state,
            # analysis args
            name="Good Analysis",
            service=Analysis.BETTER,
            configuration={"benchmark_data": "DEFAULT", "savings_target": "NOMINAL", "min_model_r_squared": 0.1},
        )

        self.meter_nat = Meter.objects.create(
            property=self.analysis_property_view.property,
            source=Meter.PORTFOLIO_MANAGER,
            source_id="Source ID",
            type=Meter.NATURAL_GAS,
        )

        self.meter_elec = Meter.objects.create(
            property=self.analysis_property_view.property,
            source=Meter.PORTFOLIO_MANAGER,
            source_id="Source ID",
            type=Meter.ELECTRICITY_GRID,
        )
        tz_obj = ZoneInfo(TIME_ZONE)
        for j in range(1, 13):
            MeterReading.objects.create(
                meter=self.meter_nat,
                start_time=make_aware(datetime(2020, j, 1, 0, 0, 0), timezone=tz_obj),
                end_time=make_aware(datetime(2020, j, 28, 0, 0, 0), timezone=tz_obj),
                reading=12345,
                source_unit="MBtu",
                conversion_factor=1.00,
            )

            MeterReading.objects.create(
                meter=self.meter_elec,
                start_time=make_aware(datetime(2020, j, 1, 0, 0, 0), timezone=tz_obj),
                end_time=make_aware(datetime(2020, j, 28, 0, 0, 0), timezone=tz_obj),
                reading=12345,
                source_unit="kWh",
                conversion_factor=1.00,
            )

    def test_build_better_input_returns_valid_bsync_document(self):
        # Setup
        meters = [
            {"meter_type": self.meter_nat.type, "readings": self.meter_nat.meter_readings.all()},
            {"meter_type": self.meter_elec.type, "readings": self.meter_elec.meter_readings.all()},
        ]

        # Act
        doc, errors = _build_better_input(self.analysis_property_view, meters)
        tree = etree.parse(BytesIO(doc))

        # Assert
        self.assertEqual(0, len(errors))

        ts_elems = tree.xpath("//auc:TimeSeries", namespaces=NAMESPACES)

        self.assertEqual(self.meter_elec.meter_readings.count() + self.meter_nat.meter_readings.count(), len(ts_elems))

    def test_build_better_input_uses_state_codes(self):
        """BuildingSync's auc:State only allows 2-letter codes; names are converted and codes are kept"""
        meters = [
            {"meter_type": self.meter_nat.type, "readings": self.meter_nat.meter_readings.all()},
            {"meter_type": self.meter_elec.type, "readings": self.meter_elec.meter_readings.all()},
        ]
        property_state = self.analysis_property_view.property_state
        for value in ["Colorado", "CO", "co"]:
            with self.subTest(state=value):
                property_state.state = value
                property_state.save()

                doc, errors = _build_better_input(self.analysis_property_view, meters)

                self.assertEqual(0, len(errors))
                tree = etree.parse(BytesIO(doc))
                states = tree.xpath("//auc:Address/auc:State", namespaces=NAMESPACES)
                self.assertEqual(["CO"], [s.text for s in states])

    def test_build_better_input_returns_errors_if_state_missing_info(self):
        # remove some required fields
        property_state = self.analysis_property_view.property_state
        property_state.property_name = None
        property_state.city = None
        property_state.save()

        # Act
        doc, errors = _build_better_input(self.analysis_property_view, [self.meter_nat, self.meter_elec])

        # Assert
        self.assertIsNone(doc)
        self.assertEqual(2, len(errors))
        self.assertTrue("BETTER analysis requires the property's name." in errors)
        self.assertTrue("BETTER analysis requires the property's city." in errors)

    def _prepare_all_properties_messages(self, **configuration):
        analysis = self.analysis_property_view.analysis
        analysis.configuration.update(configuration)
        analysis.status = Analysis.CREATING
        analysis.save()
        BETTERPipeline(analysis.id)._new_progress_data(analysis).save()

        _prepare_all_properties({None: self.analysis_property_view.id}, analysis.id)

        # the property is still analyzed on its electricity meter
        self.assertEqual(1, analysis.input_files.count())
        return AnalysisMessage.objects.filter(analysis_property_view=self.analysis_property_view)

    def test_prepare_all_properties_creates_message_for_each_dropped_meter(self):
        # Setup: gas falls to 11 readings, electricity keeps 12
        self.meter_nat.meter_readings.order_by("start_time").first().delete()

        messages = self._prepare_all_properties_messages()

        self.assertEqual(1, messages.count())
        self.assertEqual(AnalysisMessage.INFO, messages[0].type)
        self.assertIn(f"Natural Gas meter (ID {self.meter_nat.id}, source ID Source ID) has 11 monthly readings", messages[0].user_message)

    def test_prepare_all_properties_names_meter_without_readings(self):
        self.meter_nat.meter_readings.all().delete()

        messages = self._prepare_all_properties_messages()

        self.assertEqual(1, messages.count())
        self.assertIn(f"Natural Gas meter (ID {self.meter_nat.id}, source ID Source ID) has 0 monthly readings", messages[0].user_message)

    def _set_gas_readings(self, months, reading):
        self.meter_nat.meter_readings.filter(start_time__month__in=months).update(reading=reading)

    def test_get_meter_readings_sends_zero_months_as_minimum(self):
        """A heating-only gas meter is kept, with its zero months sent as 0.001 and its low month unchanged"""
        self._set_gas_readings([6, 7], 0)
        self._set_gas_readings([8], 0.5)

        selected, dropped, _ = get_meter_readings(self.analysis_property_view.property_id, {})

        self.assertEqual([], dropped)
        gas = next(m for m in selected if m["meter_type"] == Meter.NATURAL_GAS)
        self.assertEqual(12, len(gas["readings"]))
        self.assertEqual([6, 7], [r.start_time.month for r in gas["readings"] if r.reading == 0.001])
        self.assertEqual(0.5, gas["readings"][7].reading)

        doc, errors = _build_better_input(self.analysis_property_view, selected)
        self.assertEqual([], errors)
        values = etree.parse(BytesIO(doc)).xpath("//auc:IntervalReading/text()", namespaces=NAMESPACES)
        self.assertEqual(24, len(values))
        self.assertEqual(2, values.count("0.001"))

    def test_get_meter_readings_does_not_count_null_readings(self):
        self._set_gas_readings([7], None)

        selected, dropped, _ = get_meter_readings(self.analysis_property_view.property_id, {})

        self.assertEqual([Meter.ELECTRICITY_GRID], [m["meter_type"] for m in selected])
        self.assertEqual([self.meter_nat], [meter for meter, _ in dropped])
        self.assertIn("has 11 monthly readings", dropped[0][1])

    def _replace_gas_readings(self, boundaries, reading):
        """Replaces the gas readings with consecutive ones between the boundaries"""
        self.meter_nat.meter_readings.all().delete()
        MeterReading.objects.bulk_create(
            MeterReading(meter=self.meter_nat, start_time=start, end_time=end, reading=reading, source_unit="kBtu", conversion_factor=1.00)
            for start, end in pairwise(boundaries)
        )

    def _get_gas_readings(self, **config):
        selected, _, _ = get_meter_readings(self.analysis_property_view.property_id, config)
        return next((m["readings"] for m in selected if m["meter_type"] == Meter.NATURAL_GAS), None)

    @staticmethod
    def _local_dates(*dates):
        """Midnights in SEED's time zone, for (year, month) or (year, month, day)"""
        return [datetime(*date, *([1] if len(date) == 2 else []), tzinfo=ZoneInfo(TIME_ZONE)) for date in dates]

    def test_get_meter_readings_keeps_monthly_bills_as_they_are(self):
        """BETTER splits bills into calendar months itself"""
        starts = [datetime(2020, month, 15, tzinfo=UTC) for month in range(1, 13)]
        self._replace_gas_readings([*starts, datetime(2021, 1, 15, tzinfo=UTC)], 100)

        readings = self._get_gas_readings()

        self.assertEqual(starts, [r.start_time for r in readings])
        self.assertEqual({100}, {r.reading for r in readings})

    def test_get_meter_readings_converts_daily_readings_to_months(self):
        # 2020 and the first 10 days of 2021, which are too few to estimate January 2021
        days = [datetime(2020, 1, 1, tzinfo=UTC) + timedelta(days=n) for n in range(366 + 11)]
        self._replace_gas_readings(days, 10)

        readings = self._get_gas_readings()

        self.assertEqual([datetime(2020, month, 1) for month in range(1, 13)], [r.start_time for r in readings])
        self.assertAlmostEqual(310, readings[0].reading)
        self.assertAlmostEqual(290, readings[1].reading)

    def test_get_meter_readings_drops_a_few_daily_readings(self):
        self._replace_gas_readings([datetime(2020, 1, day, tzinfo=UTC) for day in range(1, 21)], 10)

        self.assertIsNone(self._get_gas_readings())

    def test_get_meter_readings_converts_quarterly_bills_to_months(self):
        self._replace_gas_readings(self._local_dates((2020, 1), (2020, 4), (2020, 7), (2020, 10), (2021, 1)), 900)

        readings = self._get_gas_readings()

        self.assertEqual(12, len(readings))
        self.assertAlmostEqual(3600, sum(r.reading for r in readings))

    def test_prepare_all_properties_creates_message_for_estimated_months(self):
        self._replace_gas_readings(self._local_dates((2020, 1), (2020, 4), (2020, 7), (2020, 10), (2021, 1)), 900)

        messages = self._prepare_all_properties_messages()

        self.assertEqual(1, messages.count())
        self.assertEqual(AnalysisMessage.INFO, messages[0].type)
        self.assertIn(f"Natural Gas meter (ID {self.meter_nat.id}, source ID Source ID) has bills", messages[0].user_message)
        self.assertIn("may be less reliable", messages[0].user_message)

    def test_prepare_all_properties_creates_no_message_for_daily_readings(self):
        self._replace_gas_readings([datetime(2020, 1, 1, tzinfo=UTC) + timedelta(days=n) for n in range(366 + 1)], 10)

        self.assertEqual(0, self._prepare_all_properties_messages().count())

    def test_prepare_all_properties_only_reports_dropped_long_bills_as_dropped(self):
        self._replace_gas_readings([datetime(2020, month, 1, tzinfo=UTC) for month in (1, 4, 7)], 900)

        messages = self._prepare_all_properties_messages()

        self.assertEqual(1, messages.count())
        self.assertIn("Meter not included in analysis", messages[0].user_message)

    def test_get_meter_readings_converts_only_the_selected_cycle(self):
        days = [datetime(2020, 1, 1, tzinfo=UTC) + timedelta(days=n) for n in range(366 + 365 + 1)]
        self._replace_gas_readings(days, 10)
        tz_obj = ZoneInfo(TIME_ZONE)
        cycle = FakeCycleFactory(organization=self.org, user=self.user).get_cycle(
            start=make_aware(datetime(2020, 1, 1), timezone=tz_obj),
            end=make_aware(datetime(2020, 12, 31), timezone=tz_obj),
        )

        readings = self._get_gas_readings(select_meters="select_cycle", cycle_id=cycle.id)

        self.assertEqual([datetime(2020, month, 1) for month in range(1, 13)], [r.start_time for r in readings])

    CALENDAR_2020 = {"select_meters": "date_range", "meter": {"start_date": "2020-01-01", "end_date": "2020-12-31"}}
    MONTHS_2020 = [datetime(2020, month, 1) for month in range(1, 13)]

    def test_get_meter_readings_leaves_out_a_bill_starting_when_the_period_ends(self):
        self._replace_gas_readings(self._local_dates(*[(2020, month) for month in range(1, 13)], (2021, 1), (2021, 2)), 100)

        readings = self._get_gas_readings(**self.CALENDAR_2020)

        self.assertEqual(12, len(readings))
        self.assertEqual(self._local_dates((2020, 12))[0], readings[-1].start_time)

    def test_get_meter_readings_cuts_long_bills_to_the_period(self):
        """Quarterly bills from December 1 cover all of 2020, but none of them starts or ends with it"""
        bills = [(2019, 12), (2020, 3), (2020, 6), (2020, 9), (2020, 12), (2021, 3)]
        self._replace_gas_readings(self._local_dates(*bills), 900)

        readings = self._get_gas_readings(**self.CALENDAR_2020)

        self.assertEqual(self.MONTHS_2020, [r.start_time for r in readings])
        self.assertAlmostEqual(900 * 31 / 91, readings[0].reading, places=3)
        self.assertAlmostEqual(900 * 31 / 90, readings[-1].reading, places=3)

    def test_get_meter_readings_converts_one_annual_bill(self):
        self._replace_gas_readings(self._local_dates((2020, 1), (2021, 1)), 3660)

        readings = self._get_gas_readings(**self.CALENDAR_2020)

        self.assertEqual(self.MONTHS_2020, [r.start_time for r in readings])

    def test_get_meter_readings_does_not_count_daily_readings_as_months(self):
        """7 monthly bills and 5 days are not 12 months, although the typical bill is monthly"""
        dates = [*[(2020, month) for month in range(1, 9)], *[(2020, 8, day) for day in range(2, 7)]]
        self._replace_gas_readings(self._local_dates(*dates), 100)

        self.assertIsNone(self._get_gas_readings())

    def test_get_meter_readings_keeps_monthly_bills_with_two_odd_lengths(self):
        dates = [(2020, 1), (2020, 1, 11), *[(2020, month) for month in range(2, 12)], (2020, 11, 11), (2020, 12, 11)]
        self._replace_gas_readings(self._local_dates(*dates), 100)

        self.assertEqual({100}, {r.reading for r in self._get_gas_readings()})

    def test_get_meter_readings_splits_months_in_local_time(self):
        self._replace_gas_readings([self._local_dates((2020, 1))[0] + timedelta(days=n) for n in range(366 + 1)], 10)
        self.meter_nat.meter_readings.filter(start_time__gte=self._local_dates((2020, 2))[0]).update(reading=100)

        readings = self._get_gas_readings()

        self.assertAlmostEqual(310, readings[0].reading, places=3)
        self.assertAlmostEqual(2900, readings[1].reading, places=3)

    def test_prepare_all_properties_drops_meter_without_usage(self):
        self._set_gas_readings(range(1, 13), 0)

        messages = self._prepare_all_properties_messages()

        self.assertEqual(1, messages.count())
        self.assertIn("has no usage in the selected period", messages[0].user_message)

    def test_prepare_all_properties_drops_meter_with_negative_readings(self):
        self._set_gas_readings([6, 7], -5)

        messages = self._prepare_all_properties_messages()

        self.assertEqual(1, messages.count())
        self.assertEqual(AnalysisMessage.INFO, messages[0].type)
        self.assertIn(
            f"Natural Gas meter (ID {self.meter_nat.id}, source ID Source ID) has negative usage in 2 of its monthly readings",
            messages[0].user_message,
        )

    def _set_daily_gas_readings(self, negative_days):
        self._replace_gas_readings([self._local_dates((2020, 1))[0] + timedelta(days=n) for n in range(366 + 1)], 10)
        june = self._local_dates((2020, 6))[0]
        self.meter_nat.meter_readings.filter(start_time__gte=june, start_time__lt=june + timedelta(days=negative_days)).update(reading=-5)

    def test_get_meter_readings_keeps_daily_readings_with_a_negative_day(self):
        """BETTER gets monthly readings, so a day of solar export matters only if its month is negative"""
        self._set_daily_gas_readings(negative_days=1)

        readings = self._get_gas_readings()

        self.assertEqual(12, len(readings))
        self.assertAlmostEqual(285, readings[5].reading, places=3)

    def test_prepare_all_properties_drops_daily_readings_with_a_negative_month(self):
        self._set_daily_gas_readings(negative_days=30)

        messages = self._prepare_all_properties_messages()

        self.assertEqual(1, messages.count())
        self.assertIn("has negative usage in 1 of its monthly readings", messages[0].user_message)

    def test_get_meter_readings_ignores_negative_readings_outside_the_selected_period(self):
        self._set_gas_readings([1], 100)
        MeterReading.objects.create(
            meter=self.meter_nat,
            start_time=datetime(2018, 1, 1, tzinfo=UTC),
            end_time=datetime(2018, 2, 1, tzinfo=UTC),
            reading=-5,
            source_unit="kBtu",
            conversion_factor=1.00,
        )

        readings = self._get_gas_readings(select_meters="date_range", meter={"start_date": "2019-12-31", "end_date": "2020-12-31"})

        self.assertEqual(12, len(readings))

    def test_process_results_keeps_earlier_results_when_the_analysis_has_none(self):
        analysis = self.analysis_property_view.analysis
        analysis.user = self.user
        analysis.status = Analysis.READY
        analysis.save()
        state = FakePropertyStateFactory(organization=self.org).get_property_state()
        state.extra_data["better_cost_savings_combined"] = 100
        state.save()
        PropertyView.objects.create(property=self.analysis_property_view.property, cycle=self.analysis_property_view.cycle, state=state)

        BETTERPipeline(analysis.id).set_analysis_status_to_running()
        _process_results(analysis.id)

        state.refresh_from_db()
        self.assertEqual(100, state.extra_data["better_cost_savings_combined"])
        self.assertFalse(AnalysisMessage.objects.filter(analysis=analysis).exists())

    def _process_better_results(self):
        analysis = self.analysis_property_view.analysis
        analysis.user = self.user
        analysis.status = Analysis.READY
        analysis.save()
        self.analysis_property_view.parsed_results = {
            "assessment": {"assessment_results": {"assessment_energy_use": {"cost_savings_combined": 123456.789}}}
        }
        self.analysis_property_view.save()
        property_view = PropertyView.objects.create(
            property=self.analysis_property_view.property,
            cycle=self.analysis_property_view.cycle,
            state=FakePropertyStateFactory(organization=self.org).get_property_state(),
        )

        BETTERPipeline(analysis.id).set_analysis_status_to_running()
        _process_results(analysis.id)

        property_view.state.refresh_from_db()
        return property_view.state.extra_data

    def test_process_results_creates_number_columns(self):
        extra_data = self._process_better_results()

        self.assertEqual(extra_data["better_cost_savings_combined"], 123456.79)
        columns = Column.objects.filter(organization=self.org, table_name="PropertyState", column_name__startswith="better_")
        self.assertTrue(columns.filter(column_name="better_cost_savings_combined").exists())
        self.assertEqual(set(columns.values_list("data_type", flat=True)), {"number"})

    def test_process_results_sets_number_type_on_existing_untyped_columns(self):
        untyped_column = Column.objects.create(
            is_extra_data=True, column_name="better_cost_savings_combined", organization=self.org, table_name="PropertyState"
        )
        self.assertEqual(untyped_column.data_type, "None")
        # an empty data type, which older data can have, is also unset. Column.save() rejects a
        # blank data type, so set it with update() like a legacy row
        blank_typed_column = Column.objects.create(
            is_extra_data=True, column_name="better_cost_savings_fuel", organization=self.org, table_name="PropertyState"
        )
        Column.objects.filter(pk=blank_typed_column.pk).update(data_type="")
        user_typed_column = Column.objects.create(
            is_extra_data=True,
            column_name="better_cost_savings_electricity",
            organization=self.org,
            table_name="PropertyState",
            data_type="string",
        )

        self._process_better_results()

        untyped_column.refresh_from_db()
        blank_typed_column.refresh_from_db()
        user_typed_column.refresh_from_db()
        self.assertEqual(untyped_column.data_type, "number")
        self.assertEqual(blank_typed_column.data_type, "number")
        # a data type chosen by the user is kept
        self.assertEqual(user_typed_column.data_type, "string")


@override_settings(SEED_BETTER_ENABLED=True)
class TestBETTERStartAnalysis(TestCase):
    """Runs the task which talks to BETTER for two properties, against a mocked BETTER API"""

    API = BETTERClient.API_URL
    REPORT = "<html>R² café</html>".encode()

    def setUp(self):
        self.user = User.objects.create_user(username="test_user@demo.com", password="test_pass", email="test_user@demo.com")
        self.org, _, _ = create_organization(self.user)
        self.org.better_analysis_api_key = encrypt_secret("better-key")
        self.org.save()
        self.analysis = FakeAnalysisFactory(organization=self.org, user=self.user).get_analysis(
            name="Test", service=Analysis.BETTER, configuration={"savings_target": "NOMINAL"}
        )
        view_factory = FakeAnalysisPropertyViewFactory(organization=self.org, user=self.user, analysis=self.analysis)
        self.views = [view_factory.get_analysis_property_view() for _ in range(2)]
        for view in self.views:
            input_file = AnalysisInputFile(content_type=AnalysisInputFile.BUILDINGSYNC, analysis=self.analysis)
            input_file.file.save(f"{view.id}.xml", ContentFile(b"<xml/>"))
            input_file.save()
        self.analysis.status = Analysis.READY
        self.analysis.save()
        BETTERPipeline(self.analysis.id)._new_progress_data(self.analysis).save()
        self.analysis.status = Analysis.QUEUED
        self.analysis.save()

        self.addCleanup(patch.stopall)
        patch("time.sleep").start()
        patch(
            "seed.analysis_pipelines.better.helpers._parse_analysis_property_view_id",
            side_effect=[view.id for view in self.views],
        ).start()

    def _add(self, method, url, body=None, status=200, **kwargs):
        if isinstance(body, dict):
            responses.add(method, f"{self.API}/{url}", json=body, status=status, **kwargs)
        else:
            responses.add(method, f"{self.API}/{url}", body=body, status=status, **kwargs)

    def _add_building(self, number, url="buildings/"):
        """Building 1 has analysis 11, building 2 has analysis 12"""
        self._add("POST", url, {"id": number}, status=201)
        self._add("POST", f"buildings/{number}/analytics/", {"id": 10 + number, "generation_result": "IN_PROGRESS"}, status=201)

    def _add_results(self, number):
        self._add("GET", f"buildings/{number}/analytics/{10 + number}/", {"generation_result": "COMPLETE", "building": number})
        self._add(
            "GET",
            f"standalone_html/building_analytics/{10 + number}/",
            self.REPORT,
            content_type="text/html",
            match=[matchers.query_param_matcher({"units": "IP"})],
        )

    def _run(self):
        _start_analysis.run(self.analysis.id)
        self.analysis.refresh_from_db()
        for view in self.views:
            view.refresh_from_db()

    def _messages(self, view=None):
        return list(
            AnalysisMessage.objects.filter(analysis=self.analysis, analysis_property_view=view).values_list("user_message", flat=True)
        )

    @responses.activate
    def test_stores_results_and_reports(self):
        for number in (1, 2):
            self._add_building(number)
            self._add_results(number)

        self._run()

        self.assertEqual([1, 2], [view.parsed_results["building"] for view in self.views])
        for view in self.views:
            with view.analysisoutputfile_set.get().file.open("rb") as f:
                self.assertEqual(self.REPORT, f.read())

    @responses.activate
    def test_waits_while_better_answers_202(self):
        for number in (1, 2):
            self._add_building(number)
            self._add("GET", f"buildings/{number}/analytics/{10 + number}/", {"generation_result": "IN_PROGRESS"}, status=202)
            self._add("GET", f"buildings/{number}/analytics/{10 + number}/", {}, status=202)
            self._add_results(number)

        self._run()

        self.assertEqual([1, 2], [view.parsed_results["building"] for view in self.views])

    def _check_other_building_is_stored(self, **failure):
        self._add_building(1)
        self._add("GET", "buildings/1/analytics/11/", **failure)
        self._add_building(2)
        self._add_results(2)

        self._run()

        self.assertEqual(Analysis.RUNNING, self.analysis.status)
        self.assertEqual({}, self.views[0].parsed_results)
        self.assertEqual(0, self.views[0].analysisoutputfile_set.count())
        self.assertEqual(1, len(self._messages(self.views[0])))
        self.assertEqual(2, self.views[1].parsed_results["building"])

    @responses.activate
    def test_throttled_building_does_not_affect_the_other(self):
        self._check_other_building_is_stored(body={"detail": "Request was throttled."}, status=429)

    @responses.activate
    def test_lost_connection_does_not_affect_the_other_building(self):
        self._check_other_building_is_stored(body=requests.ConnectionError("lost"))

    @responses.activate
    def test_read_timeout_does_not_affect_the_other_building(self):
        self._check_other_building_is_stored(body=requests.ReadTimeout("slow"))

    @responses.activate
    def test_failed_generation_is_reported(self):
        self._check_other_building_is_stored(body={"generation_result": "FAILED", "generation_message": "no model"})
        self.assertIn("no model", self._messages(self.views[0])[0])

    @responses.activate
    def test_results_are_stored_when_the_report_is_unavailable(self):
        for number in (1, 2):
            self._add_building(number)
        self._add_results(2)
        self._add("GET", "buildings/1/analytics/11/", {"generation_result": "COMPLETE", "building": 1})
        self._add("GET", "standalone_html/building_analytics/11/", "Server Error", status=500)

        self._run()

        self.assertEqual(1, self.views[0].parsed_results["building"])
        self.assertEqual(0, self.views[0].analysisoutputfile_set.count())
        self.assertEqual(1, len(self._messages(self.views[0])))

    def _add_portfolio(self, building_analyses, warning=""):
        self.analysis.configuration["portfolio_analysis"] = True
        self.analysis.save()
        self._add("POST", "portfolios/", {"id": 5}, status=201)
        for number in (1, 2):
            self._add("POST", "portfolios/5/buildings/", {"id": number}, status=201)
        self._add("POST", "portfolios/5/analytics/", {"id": 6, "warning_message": warning}, status=201)
        self._add("GET", "portfolios/5/analytics/6/generate/", {})
        self._add("GET", "portfolios/5/analytics/6/", {"generation_result": "COMPLETE", "portfolio_building_analytics": building_analyses})
        self._add("GET", "standalone_html/portfolio_analytics/6/", self.REPORT, content_type="text/html")

    @responses.activate
    def test_portfolio_keeps_the_results_it_can_get(self):
        """Neither a building missing from the results nor an empty warning stops the analysis"""
        self._add_portfolio([{"id": 22, "building_id": 2}])
        self._add("GET", "portfolios/5/analytics/6/portfolio_building_analytics/22", {"building": 2})

        self._run()

        self.assertEqual(Analysis.RUNNING, self.analysis.status)
        self.assertEqual([], self._messages())
        self.assertEqual(["BETTER's portfolio analysis did not include this property"], self._messages(self.views[0]))
        self.assertEqual(2, self.views[1].parsed_results["building"])

    @responses.activate
    def test_portfolio_keeps_other_results_when_one_cannot_be_fetched(self):
        self._add_portfolio([{"id": 21, "building_id": 1}, {"id": 22, "building_id": 2}])
        self._add("GET", "portfolios/5/analytics/6/portfolio_building_analytics/21", "Bad Gateway", status=502)
        self._add("GET", "portfolios/5/analytics/6/portfolio_building_analytics/22", {"building": 2})

        self._run()

        self.assertEqual(Analysis.RUNNING, self.analysis.status)
        self.assertEqual(1, len(self._messages(self.views[0])))
        self.assertEqual(2, self.views[1].parsed_results["building"])

    @responses.activate
    def test_portfolio_results_are_stored_when_the_report_is_unavailable(self):
        self._add_portfolio([{"id": 21, "building_id": 1}, {"id": 22, "building_id": 2}])
        responses.replace("GET", f"{self.API}/standalone_html/portfolio_analytics/6/", body="Server Error", status=500)
        for number in (1, 2):
            self._add("GET", f"portfolios/5/analytics/6/portfolio_building_analytics/2{number}", {"building": number})

        self._run()

        self.assertEqual(Analysis.RUNNING, self.analysis.status)
        self.assertEqual([1, 2], [view.parsed_results["building"] for view in self.views])
        self.assertEqual(1, len(self._messages()))

    @responses.activate
    def test_portfolio_fails_with_a_clear_message_when_no_building_is_created(self):
        self.analysis.configuration["portfolio_analysis"] = True
        self.analysis.save()
        self._add("POST", "portfolios/", {"id": 5}, status=201)
        self._add("POST", "portfolios/5/buildings/", {"detail": "no weather data"}, status=400)

        self._run()

        self.assertEqual(Analysis.FAILED, self.analysis.status)
        self.assertIn("None of the properties could be created in BETTER", self._messages())

    @responses.activate
    def test_portfolio_reports_the_error_when_its_results_cannot_be_fetched(self):
        self._add_portfolio([])
        with patch.object(BETTERClient, "run_portfolio_analysis", return_value=[]):
            responses.replace("GET", f"{self.API}/portfolios/5/analytics/6/", body="Bad Gateway", status=502)
            self._run()

        self.assertEqual(Analysis.FAILED, self.analysis.status)
        self.assertTrue(AnalysisMessage.objects.filter(analysis=self.analysis, debug_message__contains="502").exists())

    @responses.activate
    def test_building_analysis_timeout_is_returned_as_an_error(self):
        self._add_building(1)
        with patch("seed.analysis_pipelines.better.client.polling.poll", side_effect=polling.TimeoutException(None)):
            self.assertEqual((None, ["BETTER analysis timed out"]), BETTERClient("x").create_and_run_building_analysis(1, {}))


class TestEuiPipeline(TestCase):
    def setUp(self):
        self.timezone_object = ZoneInfo(TIME_ZONE)
        user_details = {
            "username": "test_user@demo.com",
            "password": "test_pass",
            "email": "test_user@demo.com",
            "first_name": "Test",
            "last_name": "User",
        }
        self.user = User.objects.create_user(**user_details)
        self.org, _, _ = create_organization(self.user)
        self.cycle = FakeCycleFactory(organization=self.org, user=self.user).get_cycle(
            start=datetime(2020, 1, 1, tzinfo=self.timezone_object)
        )
        self.test_property = FakePropertyFactory(organization=self.org).get_property()
        self.property_state = FakePropertyStateFactory(organization=self.org).get_property_state(
            gross_floor_area=ureg.Quantity(float(10000), "foot ** 2")
        )
        self.property_view = FakePropertyViewFactory(organization=self.org, user=self.user).get_property_view(
            prprty=self.test_property, cycle=self.cycle, state=self.property_state
        )
        self.meter = Meter.objects.create(
            property=self.test_property, source=Meter.PORTFOLIO_MANAGER, source_id="Source ID", type=Meter.ELECTRICITY_GRID
        )
        self.invalid_meter = Meter.objects.create(
            property=self.test_property, source=Meter.PORTFOLIO_MANAGER, source_id="Source ID", type=Meter.NATURAL_GAS
        )

    def test_invalid_property_state(self):
        self.property_state.gross_floor_area = None
        self.property_state.save()
        meter_readings_by_property_view, errors_by_property_view_id = _get_valid_meters([self.property_view.id], {"select_meters": "all"})
        self.assertDictEqual(meter_readings_by_property_view, {})
        self.assertDictEqual(errors_by_property_view_id, {self.property_view.id: [EUI_ANALYSIS_MESSAGES[ERROR_INVALID_GROSS_FLOOR_AREA]]})
        self.property_state.gross_floor_area = ureg.Quantity(float(10000), "foot ** 2")
        self.property_state.save()

    def test_invalid_meters(self):
        MeterReading.objects.filter(meter=self.invalid_meter).delete()
        MeterReading.objects.create(
            meter=self.invalid_meter,
            start_time=make_aware(datetime(2020, 1, 1, 0, 0, 0), timezone=self.timezone_object),
            end_time=make_aware(datetime(2020, 1, 28, 0, 0, 0), timezone=self.timezone_object),
            reading=12345,
            source_unit="kWh",
            conversion_factor=1.00,
        )
        meter_readings_by_property_view, errors_by_property_view_id = _get_valid_meters([self.property_view.id], {"select_meters": "all"})
        self.assertDictEqual(meter_readings_by_property_view, {})
        self.assertDictEqual(errors_by_property_view_id, {self.property_view.id: [EUI_ANALYSIS_MESSAGES[ERROR_INVALID_METER_READINGS]]})

    def test_valid_meters_use_most_recent_year(self):
        MeterReading.objects.filter(meter=self.meter).delete()
        meter_readings = []
        for j in range(1, 13):
            meter_reading = MeterReading.objects.create(
                meter=self.meter,
                start_time=make_aware(datetime(2020, j, 1, 0, 0, 0), timezone=self.timezone_object),
                end_time=make_aware(datetime(2020, j, 28, 0, 0, 0), timezone=self.timezone_object),
                reading=12345,
                source_unit="kWh",
                conversion_factor=1.00,
            )
            meter_readings.append(SimpleMeterReading(meter_reading.start_time, meter_reading.end_time, meter_reading.reading))

        # this meter should not be included in the results as its not in the year
        MeterReading.objects.create(
            meter=self.meter,
            start_time=make_aware(datetime(2019, 1, 1, 0, 0, 0), timezone=self.timezone_object),
            end_time=make_aware(datetime(2019, 1, 28, 0, 0, 0), timezone=self.timezone_object),
            reading=12345,
            source_unit="kWh",
            conversion_factor=1.00,
        )

        self.maxDiff = None
        meter_readings_by_property_view, errors_by_property_view_id = _get_valid_meters([self.property_view.id], {"select_meters": "all"})
        self.assertDictEqual(errors_by_property_view_id, {})
        self.assertDictEqual(meter_readings_by_property_view, {self.property_view.id: meter_readings})

    def test_valid_meters_use_custom_range(self):
        MeterReading.objects.filter(meter=self.meter).delete()
        meter_readings = []
        for j in range(1, 12):
            meter_reading = MeterReading.objects.create(
                meter=self.meter,
                start_time=make_aware(datetime(2020, j, 1, 0, 0, 0), timezone=self.timezone_object),
                end_time=make_aware(datetime(2020, j, 28, 0, 0, 0), timezone=self.timezone_object),
                reading=12345,
                source_unit="kWh",
                conversion_factor=1.00,
            )
            meter_readings.append(SimpleMeterReading(meter_reading.start_time, meter_reading.end_time, meter_reading.reading))

        # this meter should not be included in the results as its not in the range
        MeterReading.objects.create(
            meter=self.meter,
            start_time=make_aware(datetime(2020, 12, 1, 0, 0, 0), timezone=self.timezone_object),
            end_time=make_aware(datetime(2020, 12, 28, 0, 0, 0), timezone=self.timezone_object),
            reading=12345,
            source_unit="kWh",
            conversion_factor=1.00,
        )

        self.maxDiff = None
        config = {
            "select_meters": "date_range",
            "meter": {"start_date": datetime(2020, 1, 1, 0, 0, 0), "end_date": datetime(2020, 11, 30, 0, 0, 0)},
        }
        meter_readings_by_property_view, errors_by_property_view_id = _get_valid_meters([self.property_view.id], config)
        self.assertDictEqual(errors_by_property_view_id, {})
        self.assertDictEqual(meter_readings_by_property_view, {self.property_view.id: meter_readings})

    def test_valid_meters_use_custom_range_iso_strings(self):
        MeterReading.objects.filter(meter=self.meter).delete()
        meter_readings = []
        for j in range(1, 12):
            meter_reading = MeterReading.objects.create(
                meter=self.meter,
                start_time=make_aware(datetime(2020, j, 1, 0, 0, 0), timezone=self.timezone_object),
                end_time=make_aware(datetime(2020, j, 28, 0, 0, 0), timezone=self.timezone_object),
                reading=12345,
                source_unit="kWh",
                conversion_factor=1.00,
            )
            meter_readings.append(SimpleMeterReading(meter_reading.start_time, meter_reading.end_time, meter_reading.reading))

        MeterReading.objects.create(
            meter=self.meter,
            start_time=make_aware(datetime(2020, 12, 1, 0, 0, 0), timezone=self.timezone_object),
            end_time=make_aware(datetime(2020, 12, 28, 0, 0, 0), timezone=self.timezone_object),
            reading=12345,
            source_unit="kWh",
            conversion_factor=1.00,
        )

        self.maxDiff = None
        config = {
            "select_meters": "date_range",
            "meter": {"start_date": "2020-01-01T00:00:00", "end_date": "2020-11-30T00:00:00"},
        }
        meter_readings_by_property_view, errors_by_property_view_id = _get_valid_meters([self.property_view.id], config)
        self.assertDictEqual(errors_by_property_view_id, {})
        self.assertDictEqual(meter_readings_by_property_view, {self.property_view.id: meter_readings})

    def test_valid_meters_use_cycle(self):
        MeterReading.objects.filter(meter=self.meter).delete()
        meter_readings = []
        for j in range(1, 13):
            meter_reading = MeterReading.objects.create(
                meter=self.meter,
                start_time=make_aware(datetime(2020, j, 1, 0, 0, 0), timezone=self.timezone_object),
                end_time=make_aware(datetime(2020, j, 28, 0, 0, 0), timezone=self.timezone_object),
                reading=12345,
                source_unit="kWh",
                conversion_factor=1.00,
            )
            meter_readings.append(SimpleMeterReading(meter_reading.start_time, meter_reading.end_time, meter_reading.reading))

        # this meter should not be included in the results as its not in the cycle
        MeterReading.objects.create(
            meter=self.meter,
            start_time=make_aware(datetime(2022, 1, 1, 0, 0, 0), timezone=self.timezone_object),
            end_time=make_aware(datetime(2022, 1, 28, 0, 0, 0), timezone=self.timezone_object),
            reading=12345,
            source_unit="kWh",
            conversion_factor=1.00,
        )

        self.maxDiff = None
        config = {
            "select_meters": "select_cycle",
            "cycle_id": self.cycle.id,
        }
        meter_readings_by_property_view, errors_by_property_view_id = _get_valid_meters([self.property_view.id], config)
        self.assertDictEqual(errors_by_property_view_id, {})
        self.assertDictEqual(meter_readings_by_property_view, {self.property_view.id: meter_readings})

    def test_calculate_eui(self):
        reading_start_time = datetime(2020, 1, 1)
        reading_end_time = reading_start_time + TIME_PERIOD
        reading_amount = 78
        reading = SimpleMeterReading(reading_start_time, reading_end_time, reading_amount)
        results = _calculate_eui([reading], 123)
        self.assertEqual(results["eui"], 0.63)
        self.assertEqual(results["reading"], reading_amount)
        self.assertEqual(results["coverage"], 100)


class TestEeejPipeline(TestCase):
    def setUp(self):
        self.timezone_object = ZoneInfo(TIME_ZONE)
        user_details = {
            "username": "test_user@demo.com",
            "password": "test_pass",
            "email": "test_user@demo.com",
            "first_name": "Test",
            "last_name": "User",
        }
        self.user = User.objects.create_user(**user_details)
        self.org, _, _ = create_organization(self.user)
        self.cycle = FakeCycleFactory(organization=self.org, user=self.user).get_cycle(
            start=datetime(2020, 1, 1, tzinfo=self.timezone_object)
        )
        self.test_property = FakePropertyFactory(organization=self.org).get_property()
        self.property_state = FakePropertyStateFactory(organization=self.org).get_property_state(
            gross_floor_area=ureg.Quantity(float(10000), "foot ** 2")
        )
        self.property_view = FakePropertyViewFactory(organization=self.org, user=self.user).get_property_view(
            prprty=self.test_property, cycle=self.cycle, state=self.property_state
        )

    def test_get_location(self):
        location, status = _get_location(self.property_view)
        self.assertEqual(status, "success")
        self.assertTrue(location is not None)
        self.assertEqual(location, "1070 Hunt Street, Boring, Oregon, 97015")

    def test_get_data_for_census_tract_fetch(self):
        pvids = [self.property_view.id]
        loc_data_by_property_view, errors_by_property_view_id = _get_data_for_census_tract_fetch(pvids, self.org, True)
        self.assertEqual(errors_by_property_view_id, {})
        self.assertEqual(
            loc_data_by_property_view,
            {
                self.property_view.id: {
                    "latitude": None,
                    "longitude": None,
                    "geocoding_confidence": None,
                    "tract": None,
                    "valid_coords": False,
                    "location": "1070 Hunt Street, Boring, Oregon, 97015",
                }
            },
        )

    @responses.activate
    def test_get_eeej_indicators_from_coordinates(self):
        latitude, longitude = 39.7405, -105.0725
        property_state = FakePropertyStateFactory(organization=self.org).get_property_state(
            latitude=latitude, longitude=longitude, geocoding_confidence="High (P1AAA)"
        )
        property_view = FakePropertyViewFactory(organization=self.org, user=self.user).get_property_view(
            cycle=self.cycle, state=property_state
        )
        responses.get(
            "https://geocoding.geo.census.gov/geocoder/geographies/coordinates",
            json={"result": {"geographies": {"Census Tracts": [{"GEOID": "08059011402"}]}}},
            match=[matchers.query_param_matcher({"x": longitude, "y": latitude}, strict_match=False)],
        )

        loc_data_by_property_view, _errors_by_property_view_id = _get_data_for_census_tract_fetch([property_view.id], self.org, True)
        results, errors_by_apv_id = _get_eeej_indicators([property_view], loc_data_by_property_view)
        self.assertEqual(errors_by_apv_id, {})
        self.assertEqual(results[property_view.id]["census_tract"], "08059011402")
        self.assertEqual(results[property_view.id]["latitude"], latitude)
        self.assertEqual(results[property_view.id]["longitude"], longitude)

    def test_get_eeej_indicators(self):
        # create one disadvantaged and one not
        # make sure addresses are real so we can get a real census tract fetched from the service
        self.test_property_dac = FakePropertyFactory(organization=self.org).get_property()
        self.property_state_dac = FakePropertyStateFactory(organization=self.org).get_property_state(
            address_line_1="6715 W Colfax Ave", city="Lakewood", state="CO", postal_code="80214"
        )
        self.property_view_dac = FakePropertyViewFactory(organization=self.org, user=self.user).get_property_view(
            prprty=self.test_property_dac, cycle=self.cycle, state=self.property_state_dac
        )

        self.test_property_not_dac = FakePropertyFactory(organization=self.org).get_property()
        self.property_state_not_dac = FakePropertyStateFactory(organization=self.org).get_property_state(
            address_line_1="605 Whittier Drive", city="Beverly Hills", state="CA", postal_code="90210"
        )
        self.property_view_not_dac = FakePropertyViewFactory(organization=self.org, user=self.user).get_property_view(
            prprty=self.test_property_not_dac, cycle=self.cycle, state=self.property_state_not_dac
        )

        apv_ids = [self.property_view_dac.id, self.property_view_not_dac.id]
        apvs = [self.property_view_dac, self.property_view_not_dac]
        loc_data_by_property_view, _errors_by_property_view_id = _get_data_for_census_tract_fetch(apv_ids, self.org, True)
        # the Census geocoder is a third-party service that occasionally times out, so retry any property without results
        results = {}
        for _ in range(3):
            missing_apvs = [apv for apv in apvs if apv.id not in results]
            results |= _get_eeej_indicators(missing_apvs, loc_data_by_property_view)[0]
        self.assertEqual(len(results), 2)
        # DAC
        self.assertEqual(results[self.property_view_dac.id]["census_tract"], "08059011402")
        self.assertEqual(results[self.property_view_dac.id]["dac"], True)
        self.assertEqual(results[self.property_view_dac.id]["energy_burden_low_income"], False)
        self.assertEqual(results[self.property_view_dac.id]["energy_burden_percentile"], 12.0)
        self.assertEqual(results[self.property_view_dac.id]["number_affordable_housing"], 1)

        # non DAC
        self.assertEqual(results[self.property_view_not_dac.id]["census_tract"], "06037700700")
        self.assertEqual(results[self.property_view_not_dac.id]["dac"], False)
        self.assertEqual(results[self.property_view_not_dac.id]["energy_burden_low_income"], False)
        self.assertEqual(results[self.property_view_not_dac.id]["energy_burden_percentile"], 8.0)
        self.assertEqual(results[self.property_view_not_dac.id]["number_affordable_housing"], 0)
