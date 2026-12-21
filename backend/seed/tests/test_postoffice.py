"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

from unittest import mock

import pytest
from django.conf import settings
from django.core.exceptions import ValidationError
from django.template import TemplateSyntaxError
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from post_office.models import Email

from seed.landing.models import SEEDUser as User
from seed.lib.superperms.orgs.models import Organization
from seed.models import Measure, PostOfficeEmail, PostOfficeEmailTemplate, PropertyMeasure
from seed.tests.util import AccessLevelBaseTestCase
from seed.utils.organizations import create_organization
from seed.utils.user_templates import MAX_FILLED_LENGTH, fill_placeholders, validate_placeholders

# Template syntax other than {{ field_name }} placeholders, which can take unbounded memory and time, or reach other data
UNSUPPORTED_SYNTAX = [
    "{% load debugger_tags %}{{ owner|pdb }}",
    '{{ owner|ljust:"1000000000" }}',
    "{% lorem 100000000 w %}",
    "{% for a in owner %}{% for b in owner %}{% for c in owner %}{% endfor %}{% endfor %}{% endfor %}",
    '{% include "seed/base.html" %}',
    "{# note #}",
    "{% if 1 %}" * 2000,
]


class TestPostOffice(TestCase):
    def setUp(self):
        self.fake_user = User.objects.create(username="test")
        self.fake_org, _, _ = create_organization(self.fake_user)

    def test_default_template(self):
        template = PostOfficeEmailTemplate.objects.create()
        self.assertEqual(PostOfficeEmailTemplate.objects.count(), 1)

        template.delete()
        self.assertEqual(PostOfficeEmailTemplate.objects.count(), 0)


class TestUserTemplates(SimpleTestCase):
    def test_only_placeholders_are_supported(self):
        for source in [
            *UNSUPPORTED_SYNTAX,
            "{{ owner",
            "{{ a\nb }}",
            "{{{% lorem 100000000 w %}}}",
            "{{" + " " * 100_000,
            "{{a" + " " * 100_000,
            "{{" * 50_000,
        ]:
            with self.subTest(source=source[:40]), pytest.raises(ValidationError):
                validate_placeholders(source)

        # Extra data column names have spaces and punctuation, and CSS in the HTML part has "}}" and "%}"
        for source in (
            "Hello {{ owner }}",
            "{{owner}}",
            "{{ Lot Area }}",
            "{{ extra_data.Lot Area }}",
            "{{ Unit # }}|{{ Covered Building (75% Energy Usage) }}",
            "{{# of Units}}|{{% Occupied}}",
            "{{ Heating &amp; Cooling }}",
            "a { b: c }}",
            "td { width:100%}",
            None,
        ):
            validate_placeholders(source)

    def test_fill_placeholders(self):
        values = {
            "owner": "Jane & O'Brien",
            "gross_floor_area": 1000,
            "lot_number": None,
            "Lot Area": "5 acres",
            "Unit #": "4B",
            "# of Units": 12,
            "Covered Building (75% Energy Usage)": "Yes",
            "Heating & Cooling": "Gas",
        }

        self.assertEqual(
            fill_placeholders("{{ owner }}|{{gross_floor_area}}|{{ lot_number }}|{{ unknown }}", values), "Jane & O'Brien|1000||"
        )
        # extra data columns, also the way templates written for Django referred to them
        self.assertEqual(fill_placeholders("{{ Lot Area }}|{{ extra_data.Lot Area }}", values), "5 acres|5 acres")
        self.assertEqual(fill_placeholders("{{ Unit # }}|{{ Covered Building (75% Energy Usage) }}|{{# of Units}}", values), "4B|Yes|12")
        # the HTML editors encode the names' text, like the rest of the HTML part
        html = "<p>{{ Heating &amp; Cooling }}|{{&nbsp;Lot Area&nbsp;}}</p>"
        self.assertEqual(fill_placeholders(html, values, html=True), "<p>Gas|5 acres</p>")
        self.assertEqual(fill_placeholders("{{ Heating &amp; Cooling }}", values), "")
        self.assertEqual(fill_placeholders("<p>{{ owner }}</p>", values, html=True), "<p>Jane &amp; O&#x27;Brien</p>")
        # values aren't templates
        self.assertEqual(fill_placeholders("{{ owner }}", {"owner": "{{ secret }}"}), "{{ secret }}")
        # column names have up to 512 characters, which the prefix and the HTML editors' encoding lengthen
        name = "&" * 512
        source = "{{ " + name + " }}|{{ extra_data." + name + " }}"
        html = "{{ " + "&amp;" * 512 + " }}"
        validate_placeholders(source)
        validate_placeholders(html)
        self.assertEqual(fill_placeholders(source, {name: "long"}), "long|long")
        self.assertEqual(fill_placeholders(html, {name: "long"}, html=True), "long")

    def test_filled_values_are_limited(self):
        values = {"notes": "x" * 1000}
        fill_placeholders("{{ notes }}" * (MAX_FILLED_LENGTH // 1000), values)
        with pytest.raises(ValidationError):
            fill_placeholders("{{ notes }}" * (MAX_FILLED_LENGTH // 1000 + 1), values)


class TestPostOfficeEmailPermissions(AccessLevelBaseTestCase):
    def setUp(self):
        super().setUp()
        self.postoffice_email = PostOfficeEmail.objects.create(
            organization=self.org,
            user=self.root_owner_user,
            from_email="me@me.com",
        )

    def _test_permissions(self, client_method, url, owner_status, params=None):
        if params is None:
            params = {}
        # root owner user can
        self.login_as_root_owner()
        response = client_method(url, params, content_type="application/json")
        assert response.status_code == owner_status

        # root member user cannot
        self.login_as_root_member()
        response = client_method(url, params, content_type="application/json")
        assert response.status_code == 403

    def test_postoffice_email_list(self):
        url = reverse("api:v3:postoffice_email-list") + "?organization_id=" + str(self.org.id)
        self._test_permissions(self.client.get, url, 200)

    def test_postoffice_email_create(self):
        url = reverse("api:v3:postoffice_email-list") + "?organization_id=" + str(self.org.id)
        self._test_permissions(self.client.post, url, 201, {"from_email": "dummy@example.com", "inventory_type": "properties"})

    def test_postoffice_email_retrieve(self):
        url = reverse("api:v3:postoffice_email-detail", args=[self.postoffice_email.id]) + "?organization_id=" + str(self.org.id)
        self._test_permissions(self.client.get, url, 200)

    def test_postoffice_email_destroy(self):
        url = reverse("api:v3:postoffice_email-detail", args=[self.postoffice_email.id]) + "?organization_id=" + str(self.org.id)
        self._test_permissions(self.client.delete, url, 204)

    def test_postoffice_emails_cannot_be_changed(self):
        # Changing a sent email (e.g., its headers or context) and queueing it again would resend it
        self.login_as_root_owner()
        url = reverse("api:v3:postoffice_email-detail", args=[self.postoffice_email.id]) + "?organization_id=" + str(self.org.id)
        for method in (self.client.put, self.client.patch):
            response = method(url, {"subject": "changed", "headers": {"From": "x@example.com"}}, content_type="application/json")
            assert response.status_code == 405

        self.postoffice_email.refresh_from_db()
        assert (self.postoffice_email.subject, self.postoffice_email.headers) == ("", None)

    def test_postoffice_email_is_scoped_to_org(self):
        other_org = Organization.objects.create(name="other org")
        other_email = PostOfficeEmail.objects.create(organization=other_org, from_email="other@example.com")
        self.login_as_root_owner()

        url = reverse("api:v3:postoffice_email-list") + "?organization_id=" + str(self.org.id)
        response = self.client.get(url)
        assert response.status_code == 200
        assert [email["id"] for email in response.json()["data"]] == [self.postoffice_email.id]

        # another organization's emails cannot be retrieved or deleted
        url = reverse("api:v3:postoffice_email-detail", args=[other_email.id]) + "?organization_id=" + str(self.org.id)
        assert self.client.get(url).status_code == 404
        assert self.client.delete(url).status_code == 404
        assert PostOfficeEmail.objects.filter(pk=other_email.pk).exists()

        url = reverse("api:v3:postoffice_email-detail", args=[self.postoffice_email.id]) + "?organization_id=" + str(self.org.id)
        assert self.client.get(url).status_code == 200

    def test_postoffice_email_create_records_each_email(self):
        template = PostOfficeEmailTemplate.objects.create(organization=self.org, name="template", subject="Hello", content="Hello")
        states = [
            self.property_view_factory.get_property_view(
                state=self.property_state_factory.get_property_state(owner_email=owner_email)
            ).state
            for owner_email in ["first_owner@example.com", "second_owner@example.com"]
        ]

        self.login_as_root_owner()
        url = reverse("api:v3:postoffice_email-list") + "?organization_id=" + str(self.org.id)
        data = {
            "from_email": "dummy@example.com",
            "template_id": template.id,
            "inventory_id": [state.id for state in states],
            "inventory_type": "properties",
        }
        response = self.client.post(url, data, content_type="application/json")
        assert response.status_code == 201

        # each owner's email keeps its own recipient, and each sent email is recorded
        recipients = sorted(address for email in Email.objects.all() for address in email.to)
        assert recipients == ["first_owner@example.com", "second_owner@example.com"]
        recorded = PostOfficeEmail.objects.filter(organization=self.org).exclude(pk=self.postoffice_email.pk)
        assert sorted(address for email in recorded for address in email.to) == recipients

    def _state(self, **fields):
        return self.property_view_factory.get_property_view(
            state=self.property_state_factory.get_property_state(owner_email="owner@example.com", **fields)
        ).state

    def _send(self, template_id, *states):
        self.login_as_root_owner()
        url = reverse("api:v3:postoffice_email-list") + "?organization_id=" + str(self.org.id)
        inventory_id = [state.id for state in states or [self._state()]]
        data = {"from_email": "dummy@example.com", "template_id": template_id, "inventory_id": inventory_id, "inventory_type": "properties"}
        return self.client.post(url, data, content_type="application/json")

    def _template(self, content, organization=None, subject="Hello"):
        # saved without the serializer's validation, like templates saved before it
        return PostOfficeEmailTemplate.objects.create(
            organization=organization or self.org, name="template", subject=subject, content=content
        ).id

    def _sent_emails(self):
        return Email.objects.exclude(pk=self.postoffice_email.pk)

    def test_postoffice_email_templates_cannot_read_settings(self):
        # Owners write these templates, and sent emails are returned by the API
        response = self._send(self._template('{% load settings_value %}{% settings_value "SECRET_KEY" %}'))

        assert response.status_code == 400
        assert "Only field placeholders are supported" in response.json()["message"]["template_id"][0]
        assert not Email.objects.filter(message__contains=settings.SECRET_KEY).exists()

    @mock.patch("pdb.set_trace")
    def test_postoffice_email_templates_only_fill_placeholders(self, set_trace):
        for content in UNSUPPORTED_SYNTAX:
            with self.subTest(content=content[:40]):
                response = self._send(self._template(content))
                assert response.status_code == 400
                assert "Only field placeholders are supported" in response.json()["message"]["template_id"][0]

        response = self._send(self._template("Hello", organization=Organization.objects.create(name="other org")))
        assert response.json()["message"]["template_id"] == ["No such email template."]
        set_trace.assert_not_called()
        assert not self._sent_emails().exists()

        # post_office renders a queued email again on delivery if it has a template and a context, with only Django's
        # built-in tags and filters
        library = self._template("{% load debugger_tags %}{{ owner|pdb }}")
        email = Email.objects.create(to=["owner@example.com"], from_email="dummy@example.com", template_id=library, context={"owner": "x"})
        with self.assertRaisesMessage(TemplateSyntaxError, "'debugger_tags' is not a registered tag library"):
            email.prepare_email_message()
        set_trace.assert_not_called()

    def test_postoffice_email_templates_fill_placeholders(self):
        template = PostOfficeEmailTemplate.objects.create(
            organization=self.org,
            name="template",
            subject="Hello {{ owner }}",
            content="{{address_line_1}}|{{ Region }}|{{ Lot Area }}|{{ Covered Building (75% Energy Usage) }}|{{ unknown }}",
            html_content="<p>{{ owner }}|{{ Heating &amp; Cooling }}</p>",
        )
        extra_data = {"Region": "North", "Lot Area": "5 acres", "Covered Building (75% Energy Usage)": "Yes", "Heating & Cooling": "Gas"}
        state = self._state(owner="Jane & O'Brien", address_line_1="1 Main St", extra_data=extra_data)

        response = self._send(template.id, state)

        assert response.status_code == 201
        email = self._sent_emails().get()
        # only the HTML part is escaped
        assert (email.subject, email.message, email.html_message) == (
            "Hello Jane & O'Brien",
            "1 Main St|North|5 acres|Yes|",
            "<p>Jane &amp; O&#x27;Brien|Gas</p>",
        )
        recorded = PostOfficeEmail.objects.exclude(pk=self.postoffice_email.pk).get()
        assert (recorded.subject, recorded.message, recorded.template_id) == (email.subject, email.message, template.id)

    @mock.patch("pdb.set_trace")
    def test_postoffice_email_values_are_text(self, set_trace):
        # A measure's organization would lead to its users and their API keys, so many-to-many fields are left out
        Measure.populate_measures(self.org.id)
        state = self._state(owner="{% load debugger_tags %}{{ owner|pdb }}", address_line_1="a\nb")
        PropertyMeasure.objects.create(measure=Measure.objects.filter(organization=self.org).first(), property_state=state)

        response = self._send(self._template("{{ measures }}|{{ owner }}", subject="Hello {{ address_line_1 }}"), state)

        assert response.status_code == 201
        email = self._sent_emails().get()
        # nor are the values parsed as templates, and a subject is one line
        assert (email.subject, email.message) == ("Hello a b", "|{% load debugger_tags %}{{ owner|pdb }}")
        set_trace.assert_not_called()

    def test_postoffice_emails_are_only_sent_to_property_owners(self):
        # tax lots have no owner email
        taxlot_state = self.taxlot_view_factory.get_taxlot_view().state
        self.login_as_root_owner()
        url = reverse("api:v3:postoffice_email-list") + "?organization_id=" + str(self.org.id)
        data = {
            "from_email": "dummy@example.com",
            "template_id": self._template("Hello"),
            "inventory_id": [taxlot_state.id],
            "inventory_type": "taxlots",
        }

        response = self.client.post(url, data, content_type="application/json")

        assert response.status_code == 400
        assert response.json()["message"]["inventory_type"] == ["Emails can only be sent to property owners: tax lots have no owner email."]
        assert not self._sent_emails().exists()

    def test_postoffice_email_size_is_limited(self):
        notes = {"Notes": "x" * 1000}
        too_long_message = self._template("{{ Notes }}" * (MAX_FILLED_LENGTH // 1000 + 1))
        too_long_subject = self._template("Hello", subject="{{ Notes }}")

        for template_id, error in [
            (too_long_message, "The email would be too long."),
            (too_long_subject, "The email's subject would be too long."),
        ]:
            with self.subTest(error=error):
                response = self._send(template_id, self._state(extra_data=notes))
                assert response.status_code == 400
                assert response.json()["message"]["template_id"] == [error]

        # If any email can't be filled in, none is sent or recorded
        with self.captureOnCommitCallbacks() as callbacks:
            response = self._send(too_long_message, self._state(), self._state(extra_data=notes))
        assert response.status_code == 400
        assert callbacks == []
        assert not self._sent_emails().exists()
        assert not PostOfficeEmail.objects.exclude(pk=self.postoffice_email.pk).exists()


class TestPostOfficePermissions(AccessLevelBaseTestCase):
    def setUp(self):
        super().setUp()
        self.postoffice = PostOfficeEmailTemplate.objects.create(
            organization=self.org,
            user=self.root_owner_user,
        )

    def _test_permissions(self, client_method, url, owner_status, params=None):
        if params is None:
            params = {}
        # root owner user can
        self.login_as_root_owner()
        response = client_method(url, params, content_type="application/json")
        assert response.status_code == owner_status

        # root member user cannot
        self.login_as_root_member()
        response = client_method(url, params, content_type="application/json")
        assert response.status_code == 403

    def test_postoffice_templates_only_allow_placeholders(self):
        self.login_as_root_owner()
        url = reverse("api:v3:postoffice-list") + "?organization_id=" + str(self.org.id)
        template_count = PostOfficeEmailTemplate.objects.count()

        for field in ("subject", "content", "html_content"):
            for source in UNSUPPORTED_SYNTAX:
                with self.subTest(field=field, source=source[:40]):
                    response = self.client.post(url, {"name": "template", field: source}, content_type="application/json")
                    assert response.status_code == 400
                    assert "Only field placeholders are supported" in response.json()["message"][field][0]
        assert PostOfficeEmailTemplate.objects.count() == template_count

        data = {"name": "template", "subject": "Hello {{ owner }}", "content": "{{owner}}"}
        assert self.client.post(url, data, content_type="application/json").status_code == 201

        # an update is validated too, and leaves the template as it was
        url = reverse("api:v3:postoffice-detail", args=[self.postoffice.id]) + "?organization_id=" + str(self.org.id)
        response = self.client.put(url, {"name": "template", "html_content": "{{ owner|upper }}"}, content_type="application/json")
        assert response.status_code == 400
        self.postoffice.refresh_from_db()
        assert self.postoffice.html_content == ""

    def test_postoffice_list(self):
        url = reverse("api:v3:postoffice-list") + "?organization_id=" + str(self.org.id)
        self._test_permissions(self.client.get, url, 200)

    def test_postoffice_create(self):
        url = reverse("api:v3:postoffice-list") + "?organization_id=" + str(self.org.id)
        self._test_permissions(self.client.post, url, 201, {"name": "template"})

    def test_postoffice_retrieve(self):
        url = reverse("api:v3:postoffice-detail", args=[self.postoffice.id]) + "?organization_id=" + str(self.org.id)
        self._test_permissions(self.client.get, url, 200)

    def test_postoffice_put(self):
        url = reverse("api:v3:postoffice-detail", args=[self.postoffice.id]) + "?organization_id=" + str(self.org.id)
        self._test_permissions(self.client.put, url, 200, {"name": "template"})

    def test_postoffice_patch(self):
        url = reverse("api:v3:postoffice-detail", args=[self.postoffice.id]) + "?organization_id=" + str(self.org.id)
        self._test_permissions(self.client.patch, url, 200)

    def test_postoffice_destroy(self):
        url = reverse("api:v3:postoffice-detail", args=[self.postoffice.id]) + "?organization_id=" + str(self.org.id)
        self._test_permissions(self.client.delete, url, 204)
