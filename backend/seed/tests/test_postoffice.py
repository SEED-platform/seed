"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

from unittest import mock

from django.conf import settings
from django.template import TemplateSyntaxError
from django.test import TestCase
from django.urls import reverse
from post_office.models import Email

from seed.landing.models import SEEDUser as User
from seed.lib.superperms.orgs.models import Organization
from seed.models import Measure, PostOfficeEmail, PostOfficeEmailTemplate, PropertyMeasure
from seed.tests.util import AccessLevelBaseTestCase
from seed.utils.organizations import create_organization


class TestPostOffice(TestCase):
    def setUp(self):
        self.fake_user = User.objects.create(username="test")
        self.fake_org, _, _ = create_organization(self.fake_user)

    def test_default_template(self):
        template = PostOfficeEmailTemplate.objects.create()
        self.assertEqual(PostOfficeEmailTemplate.objects.count(), 1)

        template.delete()
        self.assertEqual(PostOfficeEmailTemplate.objects.count(), 0)


class TestPostOfficeEmailPermissions(AccessLevelBaseTestCase):
    def setUp(self):
        super().setUp()
        self.postoffice_email = PostOfficeEmail.objects.create(
            organization=self.org,
            user=self.root_owner_user,
            from_email="me@me.com",
        )

        self.success_code = {
            self.client.get: 200,
            self.client.post: 201,
            self.client.delete: 204,
            self.client.put: 200,
            self.client.patch: 200,
        }

    def _test_permissions(self, client_method, url, params=None):
        # root owner user can
        if params is None:
            params = {}
        self.login_as_root_owner()
        response = client_method(url, params, content_type="application/json")
        assert self.success_code[client_method]

        # root member user cannot
        self.login_as_root_member()
        response = client_method(url, params, content_type="application/json")
        assert response.status_code == 403

    def test_postoffice_email_list(self):
        url = reverse("api:v3:postoffice_email-list") + "?organization_id=" + str(self.org.id)
        self._test_permissions(self.client.get, url)

    def test_postoffice_email_create(self):
        url = reverse("api:v3:postoffice_email-list") + "?organization_id=" + str(self.org.id)
        self._test_permissions(self.client.post, url)

    def test_postoffice_email_retrieve(self):
        url = reverse("api:v3:postoffice_email-detail", args=[self.postoffice_email.id]) + "?organization_id=" + str(self.org.id)
        self._test_permissions(self.client.get, url)

    def test_postoffice_email_put(self):
        url = reverse("api:v3:postoffice_email-detail", args=[self.postoffice_email.id]) + "?organization_id=" + str(self.org.id)
        self._test_permissions(self.client.put, url)

    def test_postoffice_email_patch(self):
        url = reverse("api:v3:postoffice_email-detail", args=[self.postoffice_email.id]) + "?organization_id=" + str(self.org.id)
        self._test_permissions(self.client.patch, url)

    def test_postoffice_email_destroy(self):
        url = reverse("api:v3:postoffice_email-detail", args=[self.postoffice_email.id]) + "?organization_id=" + str(self.org.id)
        self._test_permissions(self.client.delete, url)

    def test_postoffice_email_is_scoped_to_org(self):
        other_org = Organization.objects.create(name="other org")
        other_email = PostOfficeEmail.objects.create(organization=other_org, from_email="other@example.com")
        self.login_as_root_owner()

        url = reverse("api:v3:postoffice_email-list") + "?organization_id=" + str(self.org.id)
        response = self.client.get(url)
        assert response.status_code == 200
        assert [email["id"] for email in response.json()["data"]] == [self.postoffice_email.id]

        # another organization's emails cannot be retrieved, changed, or deleted
        url = reverse("api:v3:postoffice_email-detail", args=[other_email.id]) + "?organization_id=" + str(self.org.id)
        assert self.client.get(url).status_code == 404
        assert self.client.patch(url, {"subject": "changed"}, content_type="application/json").status_code == 404
        assert self.client.delete(url).status_code == 404
        other_email.refresh_from_db()
        assert other_email.subject != "changed"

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

    def _template(self, content, organization=None):
        return PostOfficeEmailTemplate.objects.create(
            organization=organization or self.org, name="template", subject="Hello", content=content
        ).id

    def test_postoffice_email_templates_cannot_read_settings(self):
        # Owners write these templates, and sent emails are returned by the API
        response = self._send(self._template('{% load settings_value %}{% settings_value "SECRET_KEY" %}'))

        assert response.status_code == 400
        assert "'settings_value' is not a registered tag library" in response.json()["message"]["template_id"][0]
        assert not Email.objects.filter(message__contains=settings.SECRET_KEY).exists()

    @mock.patch("pdb.set_trace")
    def test_postoffice_email_templates_only_use_builtin_tags_and_filters(self, set_trace):
        # Saved before templates were validated. e.g., django-extensions' debugger_tags filters start pdb
        library = self._template("{% load debugger_tags %}{{ owner|pdb }}")
        cases = [
            (library, [], "The email template can't be used: 'debugger_tags' is not a registered tag library"),
            # with no loaders, templates can't include files
            (self._template('{% include "seed/base.html" %}'), [], "The email template can't be used: seed/base.html"),
            (self._template('{% url "missing" %}'), [], "The email template can't be rendered."),
            # every email is rendered before any is sent
            (
                self._template('{% if address_line_1 == "2 Main St" %}{% include "seed/base.html" %}{% endif %}'),
                [self._state(address_line_1="1 Main St"), self._state(address_line_1="2 Main St")],
                "The email template can't be used: seed/base.html",
            ),
            (self._template("Hello", organization=Organization.objects.create(name="other org")), [], "No such email template."),
        ]

        for template_id, states, error in cases:
            response = self._send(template_id, *states)
            assert response.status_code == 400
            assert error in response.json()["message"]["template_id"][0], response.json()
        set_trace.assert_not_called()
        assert not Email.objects.exclude(pk=self.postoffice_email.pk).exists()

        # post_office renders a queued email again on delivery if it has a template and a context, with the same engine
        email = Email.objects.create(to=["owner@example.com"], from_email="dummy@example.com", template_id=library, context={"owner": "x"})
        with self.assertRaisesMessage(TemplateSyntaxError, "'debugger_tags' is not a registered tag library"):
            email.prepare_email_message()
        set_trace.assert_not_called()

    @mock.patch("pdb.set_trace")
    def test_postoffice_email_templates_only_get_plain_values(self, set_trace):
        # Templates can follow relations and call methods: a measure's organization would lead to its users' API keys
        self.root_owner_user.api_key = "a" * 40
        self.root_owner_user.save()
        Measure.populate_measures(self.org.id)
        state = self._state(owner="{% load debugger_tags %}{{ owner|pdb }}")
        PropertyMeasure.objects.create(measure=Measure.objects.filter(organization=self.org).first(), property_state=state)
        content = "{% for user in measures.0.organization.users.all %}{{ user.api_key }}{% endfor %}|{{ owner }}"

        response = self._send(self._template(content), state)

        assert response.status_code == 201
        # nor are the values parsed as templates
        assert Email.objects.exclude(pk=self.postoffice_email.pk).get().message == "|{% load debugger_tags %}{{ owner|pdb }}"
        set_trace.assert_not_called()

    def test_postoffice_email_templates_render_builtin_tags_and_filters(self):
        template = PostOfficeEmailTemplate.objects.create(
            organization=self.org,
            name="template",
            subject="Hello {{ owner|upper }}",
            content="{% if address_line_1 %}About {{ address_line_1 }}{% endif %}",
            html_content="<p>{{ owner }}</p>",
        )

        response = self._send(template.id, self._state(owner="Jane Doe", address_line_1="1 Main St"))

        assert response.status_code == 201
        email = Email.objects.exclude(pk=self.postoffice_email.pk).get()
        assert (email.subject, email.message, email.html_message) == ("Hello JANE DOE", "About 1 Main St", "<p>Jane Doe</p>")
        recorded = PostOfficeEmail.objects.exclude(pk=self.postoffice_email.pk).get()
        assert (recorded.subject, recorded.message, recorded.template_id) == ("Hello JANE DOE", "About 1 Main St", template.id)

    def test_postoffice_email_context_is_read_only(self):
        # post_office would render the email's template again on delivery with a context
        self.login_as_root_owner()
        url = reverse("api:v3:postoffice_email-detail", args=[self.postoffice_email.id]) + "?organization_id=" + str(self.org.id)
        response = self.client.patch(url, {"context": {"owner": "x"}}, content_type="application/json")

        assert response.status_code == 200
        self.postoffice_email.refresh_from_db()
        assert self.postoffice_email.context is None


class TestPostOfficePermissions(AccessLevelBaseTestCase):
    def setUp(self):
        super().setUp()
        self.postoffice = PostOfficeEmailTemplate.objects.create(
            organization=self.org,
            user=self.root_owner_user,
        )

        self.success_code = {
            self.client.get: 200,
            self.client.post: 201,
            self.client.delete: 204,
            self.client.put: 200,
            self.client.patch: 200,
        }

    def _test_permissions(self, client_method, url, params=None):
        # root owner user can
        if params is None:
            params = {}
        self.login_as_root_owner()
        response = client_method(url, params, content_type="application/json")
        assert self.success_code[client_method]

        # root member user cannot
        self.login_as_root_member()
        response = client_method(url, params, content_type="application/json")
        assert response.status_code == 403

    def test_postoffice_templates_can_only_load_builtin_tags_and_filters(self):
        self.login_as_root_owner()
        url = reverse("api:v3:postoffice-list") + "?organization_id=" + str(self.org.id)
        template_count = PostOfficeEmailTemplate.objects.count()

        for field in ("subject", "content", "html_content"):
            for library in ("debugger_tags", "static"):
                data = {"name": "template", field: f"{{% load {library} %}}"}
                response = self.client.post(url, data, content_type="application/json")
                assert response.status_code == 400
                assert f"'{library}' is not a registered tag library" in response.json()["message"][field][0]
        assert PostOfficeEmailTemplate.objects.count() == template_count

        data = {"name": "template", "subject": "Hello {{ owner|title }}", "content": "{% if owner %}{{ owner }}{% endif %}"}
        assert self.client.post(url, data, content_type="application/json").status_code == 201

    def test_postoffice_list(self):
        url = reverse("api:v3:postoffice-list") + "?organization_id=" + str(self.org.id)
        self._test_permissions(self.client.get, url)

    def test_postoffice_create(self):
        url = reverse("api:v3:postoffice-list") + "?organization_id=" + str(self.org.id)
        self._test_permissions(self.client.post, url)

    def test_postoffice_retrieve(self):
        url = reverse("api:v3:postoffice-detail", args=[self.postoffice.id]) + "?organization_id=" + str(self.org.id)
        self._test_permissions(self.client.get, url)

    def test_postoffice_put(self):
        url = reverse("api:v3:postoffice-detail", args=[self.postoffice.id]) + "?organization_id=" + str(self.org.id)
        self._test_permissions(self.client.put, url)

    def test_postoffice_patch(self):
        url = reverse("api:v3:postoffice-detail", args=[self.postoffice.id]) + "?organization_id=" + str(self.org.id)
        self._test_permissions(self.client.patch, url)

    def test_postoffice_destroy(self):
        url = reverse("api:v3:postoffice-detail", args=[self.postoffice.id]) + "?organization_id=" + str(self.org.id)
        self._test_permissions(self.client.delete, url)
