"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import calendar
from datetime import UTC, date, datetime
from unittest import mock, skipUnless
from zoneinfo import ZoneInfo

import pandas as pd
import requests
from django.test import SimpleTestCase, override_settings

from seed.agent import meter_model, weather
from seed.agent.meter_model import ChangePointModel, meter_intent
from seed.agent.property_agent import PropertyAgent
from seed.models import Meter, MeterReading, PropertyState, PropertyView
from seed.tests.test_agent import FakeLLM, monthly
from seed.tests.test_agent_advisor import AdvisorTestCase

# Two years of monthly mean temperatures (°F), cold winters and warm summers
TEMPERATURES = [30, 34, 43, 54, 64, 73, 78, 76, 69, 57, 46, 36] * 2


def heating(temperature):
    """A gas meter: 100 kBtu/day of baseload, and 20 more for each °F below 60"""
    return 100 + 20 * max(60 - temperature, 0)


def heating_and_cooling(temperature):
    """An electric meter: 500 kBtu/day of baseload, 5 more for each °F below 45 and 30 more for each °F above 65"""
    return 500 + 5 * max(45 - temperature, 0) + 30 * max(temperature - 65, 0)


TZ = "America/Los_Angeles"

needs_opendsm = skipUnless(meter_model.can_fit(), "OpenDSM has no build for Intel Macs")


def hourly(years=(2022, 2023), tz=TZ) -> pd.Series:
    """Hourly temperatures (°F) that hold each month at its value in TEMPERATURES"""
    hours = pd.date_range(f"{years[0]}-01-01", f"{years[-1] + 1}-01-01", freq="h", tz=tz, inclusive="left")
    return pd.Series([float(TEMPERATURES[hour.month - 1]) for hour in hours], index=hours)


def uses(per_day, years=(2022, 2023)) -> dict[date, float]:
    """Monthly totals (kBtu) of per_day(the month's temperature)"""
    return {
        date(year, month, 1): per_day(TEMPERATURES[month - 1]) * calendar.monthrange(year, month)[1]
        for year in years
        for month in range(1, 13)
    }


def fit_change_point(monthly_uses, temperatures=None, **kwargs) -> ChangePointModel:
    model = meter_model.fit_change_point(monthly_uses, hourly() if temperatures is None else temperatures, **kwargs)
    assert model is not None
    return model


@needs_opendsm
class ChangePointFitTests(SimpleTestCase):
    def test_a_heating_meter_gets_a_three_parameter_heating_model(self):
        model = fit_change_point(uses(heating))

        self.assertEqual(model.kind, "3PH")
        self.assertAlmostEqual(model.intercept, 100, delta=2)
        self.assertAlmostEqual(model.heating_slope, 20, delta=1)
        self.assertAlmostEqual(model.heating_change_point, 60, delta=2)
        self.assertGreater(model.r2, 0.99)
        self.assertEqual(model.months, 24)

    def test_heating_and_cooling_get_five_parameters(self):
        model = fit_change_point(uses(heating_and_cooling))

        self.assertEqual(model.kind, "5P")
        self.assertAlmostEqual(model.cooling_slope, 30, delta=2)
        self.assertAlmostEqual(model.cooling_change_point, 65, delta=2)
        self.assertAlmostEqual(model.predict(78), 500 + 30 * 13, delta=25)

    def test_use_that_does_not_follow_the_weather_is_a_weak_fit(self):
        model = fit_change_point({month: 400.0 * calendar.monthrange(month.year, month.month)[1] for month in uses(heating)})

        self.assertAlmostEqual(model.intercept, 400, delta=5)
        self.assertLess(max(model.heating_slope or 0, model.cooling_slope or 0), 1)
        self.assertLess(model.r2, meter_model.WEAK_FIT_R2)
        self.assertIn("The fit is weak", meter_model.describe("Electric - Grid", model))

    def test_a_constant_model_is_described_without_slopes(self):
        model = ChangePointModel(
            kind="1P",
            intercept=400,
            heating_slope=None,
            heating_change_point=None,
            cooling_slope=None,
            cooling_change_point=None,
            r2=0.0,
            cv_rmse=0.01,
            months=12,
        )

        text = meter_model.describe("Electric - Grid", model)

        self.assertIn("**Electric - Grid**: no weather dependence: about 400 kBtu/day whatever the temperature", text)
        self.assertNotIn("The fit is weak", text)

    def test_more_than_a_year_is_fitted_but_said_to_be_outside_caltrack(self):
        two_years = fit_change_point(uses(heating))
        one_year = fit_change_point(uses(heating, years=(2022,)), hourly(years=(2022,)), min_months=10)

        self.assertIn("CalTRACK fits a model to one year", " ".join(two_years.issues))
        self.assertEqual(one_year.issues, ())
        self.assertIn("Outside CalTRACK's data sufficiency rules", meter_model.describe("Natural Gas", two_years))
        self.assertNotIn("Outside CalTRACK", meter_model.describe("Natural Gas", one_year))

    def test_a_missing_month_is_a_gap(self):
        monthly_uses = uses(heating)
        del monthly_uses[date(2022, 4, 1)]

        # The rules it breaks are in the answer, not in SEED's log (OpenDSM would list every missing day)
        # (assertNoLogs of "eemeter" itself would set that logger's level, so the root logger, which prints, is watched)
        with self.assertNoLogs(level="WARNING"):
            model = fit_change_point(monthly_uses)

        self.assertEqual((model.kind, model.months), ("3PH", 23))
        self.assertIn("some months are missing", model.issues)

    def test_the_rules_broken_are_said_in_plain_words(self):
        rule = mock.Mock(qualified_name="eemeter.sufficiency_criteria.missing_monthly_temperature_data", description="More than 10%.")
        unknown = mock.Mock(qualified_name="eemeter.sufficiency_criteria.something_new", description="Something new happened.")

        self.assertEqual(meter_model._issue(rule), "some months lack temperatures for more than a tenth of their days")
        self.assertEqual(meter_model._issue(unknown), "Something new happened")

    def test_a_model_needs_a_year(self):
        first_months = dict(list(uses(heating).items())[:11])
        self.assertIsNone(meter_model.fit_change_point(first_months, hourly()))

    def test_a_question_for_each_year_is_recognized(self):
        self.assertTrue(meter_model.yearly_intent(meter_model.YEARLY_QUESTION))
        self.assertTrue(meter_model.yearly_intent("How has the change point model changed year by year?"))
        self.assertFalse(meter_model.yearly_intent("Create a change-point model"))

    def test_the_description_states_the_change_point_and_slope(self):
        model = ChangePointModel(
            kind="3PH",
            intercept=100,
            heating_slope=20,
            heating_change_point=60,
            cooling_slope=None,
            cooling_change_point=None,
            r2=0.995,
            cv_rmse=0.02,
            months=12,
        )

        text = meter_model.describe("Natural Gas", model)

        self.assertIn("**Natural Gas**: heating model (3 parameters): baseload 100 kBtu/day", text)
        self.assertIn("below 60 °F, use rises 20.0 kBtu/day for each °F colder", text)
        self.assertIn("R² 0.99, CV(RMSE) 2%, from 12 months", text)

    def test_questions_about_meter_data_and_change_points_are_recognized(self):
        for question in (
            "Plot the meter data",
            "Plot the meter data and fit a change-point model",
            "Show the monthly energy use",
            "chart gas usage",
            "Fit a change point model",
            "Create a change-point model",
            "Show the change-point model for each year",
        ):
            self.assertTrue(meter_intent(question), question)
        for question in ("Plot site EUI over the cycles", "What is the gross floor area?", "Which meters does it have?"):
            self.assertFalse(meter_intent(question), question)

    def test_only_a_question_about_models_fits_them(self):
        for question in (
            "Plot the meter data and fit a change-point model",
            "Create a change-point model of the meter data",
            meter_model.MODEL_QUESTION,
            meter_model.YEARLY_QUESTION,
            "Show a model of the meter data for each year",
            "Is its use weather-sensitive?",
        ):
            self.assertTrue(meter_model.model_intent(question), question)
        for question in ("Plot the meter data", "Show the monthly energy use", "chart gas usage", "Plot the meter data by year"):
            self.assertFalse(meter_model.model_intent(question), question)


class WeatherTests(SimpleTestCase):
    def location(self, frame):
        location = mock.Mock()
        location.load_data.return_value = (frame, [])
        location.provenance = {"ghcnh": mock.Mock(station_id="USW00093738", distance_meters=3755.4)}
        return location

    def test_observations_in_celsius_become_fahrenheit_and_only_a_rounded_location_is_used(self):
        hours = pd.date_range("2023-01-01", "2023-03-01", freq="h", tz="UTC", inclusive="left")
        frame = pd.DataFrame({"temperature": 0.0}, index=hours)
        location = self.location(frame)
        with mock.patch("seed.agent.weather.eeweather.WeatherLocation", return_value=location) as make:
            found = weather.hourly_temperatures(38.8978021, -77.05510065, date(2023, 1, 1), date(2023, 2, 1), ZoneInfo(TZ))

        make.assert_called_once_with(38.9, -77.06)
        start, end = location.load_data.call_args.args[:2]
        # EEweather takes UTC only
        self.assertEqual((start.tzinfo, end.tzinfo), (UTC, UTC))
        self.assertEqual(start, datetime(2023, 1, 1, tzinfo=ZoneInfo(TZ)))
        self.assertEqual(end, datetime(2023, 3, 1, tzinfo=ZoneInfo(TZ)))
        self.assertEqual(float(found.hourly.iloc[0]), 32.0)
        self.assertEqual(str(pd.DatetimeIndex(found.hourly.index).tz), TZ)
        self.assertEqual(found.source, "NOAA hourly weather observations (GHCNh), station USW00093738, 3.8 km from the building")

    def test_a_month_needs_most_of_its_hours(self):
        temperatures = hourly(years=(2023,))
        index = pd.DatetimeIndex(temperatures.index)
        temperatures[(index.month == 2) & (index.day > 5)] = float("nan")

        means = weather.monthly_means(temperatures)

        self.assertEqual(means[date(2023, 1, 1)], 30.0)
        self.assertNotIn(date(2023, 2, 1), means)
        self.assertEqual(len(means), 11)

    def test_a_service_that_fails_says_so(self):
        location = mock.Mock()
        location.load_data.side_effect = requests.ConnectionError("down")
        with (
            mock.patch("seed.agent.weather.eeweather.WeatherLocation", return_value=location),
            self.assertRaisesMessage(weather.WeatherError, "could not be reached"),
        ):
            weather.hourly_temperatures(39.7, -105.2, date(2023, 1, 1), date(2023, 12, 1), ZoneInfo(TZ))

    def test_no_temperatures_near_the_building_are_said(self):
        hours = pd.date_range("2023-01-01", "2023-02-01", freq="h", tz="UTC", inclusive="left")
        location = self.location(pd.DataFrame({"temperature": float("nan")}, index=hours))
        with (
            mock.patch("seed.agent.weather.eeweather.WeatherLocation", return_value=location),
            self.assertRaisesMessage(weather.WeatherError, "No weather station near the building"),
        ):
            weather.hourly_temperatures(39.7, -105.2, date(2023, 1, 1), date(2023, 1, 1), ZoneInfo(TZ))

    @override_settings(SEED_AGENT_WEATHER_ENABLED=False)
    def test_it_can_be_turned_off(self):
        self.assertFalse(weather.enabled())
        with (
            mock.patch("seed.agent.weather.eeweather.WeatherLocation") as make,
            self.assertRaisesMessage(weather.WeatherError, "turned off"),
        ):
            weather.hourly_temperatures(39.7, -105.2, date(2023, 1, 1), date(2023, 12, 1), ZoneInfo(TZ))
        make.assert_not_called()


@needs_opendsm
class MeterChartTests(AdvisorTestCase):
    def add_meter(self, view, meter_type, per_day):
        """Two years of monthly readings, 2022 and 2023, of per_day(temperature) kBtu a day"""
        meter = Meter.objects.create(property=view.property, type=meter_type, source=Meter.PORTFOLIO_MANAGER)
        for year in (2022, 2023):
            amounts = {month: per_day(TEMPERATURES[month - 1]) * calendar.monthrange(year, month)[1] for month in range(1, 13)}
            for start, end, kbtu in monthly(year, amounts):
                MeterReading.objects.create(
                    meter=meter, start_time=start, end_time=end, reading=kbtu, source_unit="kBtu (thousand Btu)", conversion_factor=1
                )

    def temperatures(self, *_args):
        return weather.Temperatures(hourly=hourly(), source="NOAA hourly weather observations (GHCNh), station TEST")

    def locate(self, view):
        PropertyState.objects.filter(pk=view.state_id).update(latitude=38.9, longitude=-77.05)
        return PropertyView.objects.get(pk=view.pk)

    def test_the_answer_charts_each_fuel_by_month_and_fits_a_model_to_each(self):
        self.add_meter(self.root_view, Meter.NATURAL_GAS, heating)
        self.add_meter(self.root_view, Meter.ELECTRICITY_GRID, heating_and_cooling)
        view = self.locate(self.root_view)

        with mock.patch("seed.agent.meter_model.weather.hourly_temperatures", side_effect=self.temperatures) as lookup:
            events = list(PropertyAgent(FakeLLM()).ask(view, "Plot the meter data and fit a change-point model"))

        self.assertEqual(lookup.call_args.args[:2], (38.9, -77.05))
        chart = next(event for event in events if event["type"] == "meter_chart")
        self.assertEqual(chart["fuels"], ["Electric - Grid", "Natural Gas"])
        self.assertEqual(len(chart["months"]), 24)
        self.assertEqual(chart["months"][0]["month"], "2022-01")
        self.assertEqual(chart["months"][0]["temperature"], 30.0)
        self.assertAlmostEqual(chart["months"][0]["values"]["Natural Gas"], heating(30) * 31, places=0)
        self.assertEqual({model["fuel"]: model["kind"] for model in chart["models"]}, {"Electric - Grid": "5P", "Natural Gas": "3PH"})
        gas = next(model for model in chart["models"] if model["fuel"] == "Natural Gas")
        self.assertEqual(len(gas["points"]), 24)
        self.assertEqual([point["temperature"] for point in gas["line"]][::2], [30.0, 78.0])
        self.assertAlmostEqual(gas["line"][1]["temperature"], 60, delta=2)
        self.assertEqual(chart["weather"], "NOAA hourly weather observations (GHCNh), station TEST")

        text = "".join(event["text"] for event in events if event["type"] == "token")
        self.assertIn("24 months, Jan 2022 to Dec 2023", text)
        self.assertIn("**Natural Gas**: heating model (3 parameters)", text)
        self.assertEqual(events[-1]["type"], "done")

    def test_a_plot_of_the_meter_data_has_the_temperatures_and_no_models(self):
        self.add_meter(self.root_view, Meter.NATURAL_GAS, heating)
        view = self.locate(self.root_view)
        llm = FakeLLM(chat_replies=["record | What is the gross floor area?"])

        with (
            mock.patch("seed.agent.meter_model.weather.hourly_temperatures", side_effect=self.temperatures),
            mock.patch("seed.agent.meter_model.fit_change_point") as fit,
        ):
            events = list(PropertyAgent(llm).ask(view, "Plot the meter data", suggest=True))

        fit.assert_not_called()
        chart = next(event for event in events if event["type"] == "meter_chart")
        self.assertEqual(chart["models"], [])
        self.assertEqual(chart["months"][0]["temperature"], 30.0)
        self.assertEqual(chart["weather"], "NOAA hourly weather observations (GHCNh), station TEST")
        text = "".join(event["text"] for event in events if event["type"] == "token")
        self.assertIn("24 months, Jan 2022 to Dec 2023", text)
        self.assertIn("monthly means of hourly observations from NOAA", text)
        self.assertNotIn("model", text)
        self.assertNotIn("Fitting", " ".join(event["text"] for event in events if event["type"] == "status"))
        # the models are offered first
        self.assertEqual(events[-1], {"type": "suggestions", "questions": [meter_model.MODEL_QUESTION, "What is the gross floor area?"]})

    def test_without_opendsm_it_charts_and_says_why_there_is_no_model(self):
        self.add_meter(self.root_view, Meter.NATURAL_GAS, heating)
        view = self.locate(self.root_view)

        with (
            mock.patch("seed.agent.meter_model.weather.hourly_temperatures", side_effect=self.temperatures),
            mock.patch("seed.agent.meter_model.can_fit", return_value=False),
        ):
            chart, text, _ = meter_model.meter_chart(view)

        assert chart is not None
        self.assertEqual((len(chart["months"]), chart["models"], chart["months"][0]["temperature"]), (24, [], 30.0))
        self.assertIn("models are not available on this server", text)
        self.assertNotIn("a model needs", text)

        # nor is a model offered after a plot
        with (
            mock.patch("seed.agent.meter_model.weather.hourly_temperatures", side_effect=self.temperatures),
            mock.patch("seed.agent.meter_model.can_fit", return_value=False),
        ):
            llm = FakeLLM(chat_replies=["record | What is the gross floor area?"])
            events = list(PropertyAgent(llm).ask(view, "Plot the meter data", suggest=True))
        self.assertEqual(events[-1], {"type": "suggestions", "questions": ["What is the gross floor area?"]})

    def test_without_a_location_it_charts_and_says_why_there_is_no_model(self):
        self.add_meter(self.root_view, Meter.NATURAL_GAS, heating)
        PropertyState.objects.filter(pk=self.root_view.state_id).update(latitude=None, longitude=None, long_lat=None)
        view = PropertyView.objects.get(pk=self.root_view.pk)

        with mock.patch("seed.agent.meter_model.weather.hourly_temperatures") as lookup:
            events = list(PropertyAgent(FakeLLM()).ask(view, "Create a change-point model"))

        lookup.assert_not_called()
        chart = next(event for event in events if event["type"] == "meter_chart")
        self.assertEqual((chart["models"], chart["weather"]), ([], None))
        self.assertIn(
            "no latitude and longitude in SEED, so there are no outdoor temperatures and no change-point model",
            "".join(event["text"] for event in events if event["type"] == "token"),
        )

    def test_when_the_weather_service_fails_it_still_charts(self):
        self.add_meter(self.root_view, Meter.NATURAL_GAS, heating)
        view = self.locate(self.root_view)

        with mock.patch("seed.agent.meter_model.weather.hourly_temperatures", side_effect=weather.WeatherError("Service down.")):
            modelled = list(PropertyAgent(FakeLLM()).ask(view, "Create a change-point model"))
            plotted = list(PropertyAgent(FakeLLM()).ask(view, "Plot the meter data"))

        self.assertTrue(any(event["type"] == "meter_chart" for event in modelled))
        self.assertIn("Service down. There is no change-point model.", "".join(e["text"] for e in modelled if e["type"] == "token"))
        plotted_text = "".join(e["text"] for e in plotted if e["type"] == "token")
        self.assertIn("Service down.", plotted_text)
        self.assertNotIn("model", plotted_text)

    def test_a_property_without_meters_has_nothing_to_plot(self):
        events = list(PropertyAgent(FakeLLM()).ask(self.root_view, "Plot the meter data"))

        self.assertFalse(any(event["type"] == "meter_chart" for event in events))
        self.assertIn("no energy meter readings", "".join(event["text"] for event in events if event["type"] == "token"))

    def test_too_few_months_for_a_model_are_said(self):
        meter = Meter.objects.create(property=self.root_view.property, type=Meter.NATURAL_GAS, source=Meter.PORTFOLIO_MANAGER)
        for start, end, kbtu in monthly(2023, dict.fromkeys(range(1, 7), 1000)):
            MeterReading.objects.create(
                meter=meter, start_time=start, end_time=end, reading=kbtu, source_unit="kBtu (thousand Btu)", conversion_factor=1
            )
        view = self.locate(self.root_view)

        with mock.patch("seed.agent.meter_model.weather.hourly_temperatures", side_effect=self.temperatures):
            events = list(PropertyAgent(FakeLLM()).ask(view, "Create a change-point model"))

        self.assertIn("6 whole months with temperatures, and a model needs 12", "".join(e["text"] for e in events if e["type"] == "token"))

    def test_a_model_of_all_the_data_offers_one_for_each_year_first(self):
        self.add_meter(self.root_view, Meter.NATURAL_GAS, heating)
        view = self.locate(self.root_view)
        llm = FakeLLM(chat_replies=["record | What is the gross floor area?"])

        with mock.patch("seed.agent.meter_model.weather.hourly_temperatures", side_effect=self.temperatures):
            events = list(PropertyAgent(llm).ask(view, "Create a change-point model", suggest=True))

        text = "".join(event["text"] for event in events if event["type"] == "token")
        self.assertIn("Fitted to all of them, Jan 2022 to Dec 2023. Outside CalTRACK's data sufficiency rules", text)
        self.assertIn("computed on daily values", text)
        self.assertIn(meter_model.YEARLY_OFFER, text)
        self.assertEqual(events[-1], {"type": "suggestions", "questions": [meter_model.YEARLY_QUESTION, "What is the gross floor area?"]})

    def test_a_month_without_readings_of_a_fuel_is_missing_and_not_zero(self):
        self.add_meter(self.root_view, Meter.ELECTRICITY_GRID, heating_and_cooling)
        self.add_meter(self.root_view, Meter.NATURAL_GAS, heating)
        MeterReading.objects.filter(meter__type=Meter.NATURAL_GAS, start_time__gte=datetime(2023, 7, 1, tzinfo=UTC)).delete()

        with mock.patch("seed.agent.meter_model.weather.hourly_temperatures", side_effect=self.temperatures):
            chart, text, _ = meter_model.meter_chart(self.locate(self.root_view), fit=False)

        assert chart is not None
        self.assertEqual(set(chart["months"][0]["values"]), {"Electric - Grid", "Natural Gas"})
        self.assertEqual(set(chart["months"][-1]["values"]), {"Electric - Grid"})
        self.assertIn("Natural Gas has no readings in 6 of the months", text)

    def test_electricity_that_is_relabeled_is_one_series(self):
        self.add_meter(self.root_view, Meter.ELECTRICITY_UNKNOWN, heating_and_cooling)
        self.add_meter(self.root_view, Meter.ELECTRICITY_GRID, heating_and_cooling)
        relabeled = datetime(2023, 7, 1, tzinfo=UTC)
        MeterReading.objects.filter(meter__type=Meter.ELECTRICITY_UNKNOWN, start_time__gte=relabeled).delete()
        MeterReading.objects.filter(meter__type=Meter.ELECTRICITY_GRID, start_time__lt=relabeled).delete()

        with mock.patch("seed.agent.meter_model.weather.hourly_temperatures", side_effect=self.temperatures):
            chart, text, _ = meter_model.meter_chart(self.locate(self.root_view), fit=False)

        assert chart is not None
        self.assertEqual(chart["fuels"], ["Electric - Grid"])
        self.assertTrue(all(set(month["values"]) == {"Electric - Grid"} for month in chart["months"]))
        self.assertNotIn("has no readings", text)

    def test_electricity_with_one_label_keeps_it(self):
        self.add_meter(self.root_view, Meter.ELECTRICITY_UNKNOWN, heating_and_cooling)

        with mock.patch("seed.agent.meter_model.weather.hourly_temperatures", side_effect=self.temperatures):
            chart, _, _ = meter_model.meter_chart(self.locate(self.root_view), fit=False)

        assert chart is not None
        self.assertEqual(chart["fuels"], ["Electric - Unknown"])

    def test_baseloads_are_compared_only_between_models_of_a_kind_that_fit(self):
        def model(kind, intercept, r2):
            sloped = kind == "3PH"
            return ChangePointModel(kind, intercept, 20.0 if sloped else None, 60.0 if sloped else None, None, None, r2, 0.1, 12)

        months = list(uses(heating))
        temperatures = dict(zip(months, map(float, TEMPERATURES), strict=True))
        usage = {month: {"Natural Gas": use} for month, use in uses(heating).items()}
        for first, last, compared in (
            (model("3PH", 100, 0.9), model("3PH", 80, 0.9), True),
            (model("1P", 100, 0.0), model("1P", 80, 0.0), True),
            (model("1P", 500, 0.0), model("3PH", 100, 0.9), False),
            (model("3PH", 100, 0.9), model("3PH", 80, 0.2), False),
        ):
            with (
                self.subTest(first=first.kind, last=last.kind, r2=last.r2),
                mock.patch.object(meter_model, "_fit", side_effect=[first, last]),
            ):
                text = meter_model._yearly("Natural Gas", months, usage, hourly(), temperatures, [])
                self.assertEqual("the baseload went from" in text, compared)
                self.assertEqual("are not compared" in text, not compared)

    def test_each_year_gets_its_own_model(self):
        self.add_meter(self.root_view, Meter.NATURAL_GAS, heating)
        view = self.locate(self.root_view)

        with mock.patch("seed.agent.meter_model.weather.hourly_temperatures", side_effect=self.temperatures):
            events = list(PropertyAgent(FakeLLM()).ask(view, meter_model.YEARLY_QUESTION, suggest=True))

        chart = next(event for event in events if event["type"] == "meter_chart")
        self.assertEqual(
            [(model["fuel"], model["year"], model["kind"]) for model in chart["models"]],
            [("Natural Gas", 2022, "3PH"), ("Natural Gas", 2023, "3PH")],
        )
        text = "".join(event["text"] for event in events if event["type"] == "token")
        self.assertIn("**Natural Gas**, a model for each year:", text)
        self.assertRegex(text, r"\| 2022 \| heating \| (99|100|101) \| (59|60|61) \| ")
        self.assertRegex(text, r"From 2022 to 2023 the baseload went from \d+ to \d+ kBtu/day \([+-][01]%\)\.")
        self.assertNotIn("Some years are outside CalTRACK", text)
        self.assertNotIn(meter_model.YEARLY_OFFER, text)
        # the yearly models are not offered again
        self.assertNotIn(meter_model.YEARLY_QUESTION, next((e["questions"] for e in events if e["type"] == "suggestions"), []))
