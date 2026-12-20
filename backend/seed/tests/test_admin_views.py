"""
SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
"""

import io
import json
import re

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.contrib.sites.models import Site
from django.core import mail
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from django.urls import reverse, reverse_lazy
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode

from seed.lib.superperms.orgs.models import ROLE_OWNER, Organization, OrganizationUser
from seed.utils.organizations import create_organization

# Custom user model compatibility
User = get_user_model()


class AdminViewsTest(TestCase):
    def setUp(self):
        admin_user_details = {"username": "admin@testserver", "email": "admin@testserver", "password": "admin_passS1"}
        self.admin_user = User.objects.create_superuser(**admin_user_details)
        self.client.login(**admin_user_details)

        user_details = {"username": "testuser@seed.test", "email": "testuser@seed.test", "password": "user_passS1"}
        self.user = User.objects.create_user(**user_details)

        # for some reason we can't reverse api:v3:organizations-create
        # so we use -list b/c it's the same url but with different HTTP method
        self.add_org_url = reverse_lazy("api:v3:organizations-list")
        self.add_user_url = reverse_lazy("api:v3:user-list")

    def _post_json(self, url, data):
        """
        Handles posting a python object as json to a given url.
        """
        data_json = json.dumps(data)
        res = self.client.post(url, data_json, content_type="application/json")
        res.body = json.loads(res.content)
        return res

    def _is_org_owner(self, user, org):
        """
        Tests whether a given user is the owner of an org.
        Handles traversing the somewhat ugly org object relationships.
        """
        return OrganizationUser.objects.filter(organization=org, user=user, role_level=ROLE_OWNER).exists()

    def test_add_org(self):
        """
        Happy path test for creating a new org.
        """
        data = {"user_id": self.admin_user.pk, "organization_name": "New Org"}
        res = self._post_json(self.add_org_url, data)

        self.assertEqual(res.body["status"], "success")
        self.assertEqual(Organization.objects.count(), 1)

        new_org = Organization.objects.first()
        self.assertTrue(self._is_org_owner(self.admin_user, new_org))
        self.assertEqual(new_org.name, data["organization_name"])

    def test_add_org_dupe(self):
        """
        Trying to create an org with a dupe name fails.
        """
        create_organization(user=self.admin_user, org_name="Orgname")
        data = {"user_id": self.user.pk, "organization_name": "Orgname"}

        res = self._post_json(self.add_org_url, data)

        self.assertEqual(res.body["status"], "error")
        self.assertEqual(Organization.objects.count(), 1)

        # and most importantly, the admin/owner of the org did not change
        org = Organization.objects.first()
        self.assertTrue(self._is_org_owner(self.admin_user, org))

    def test_add_user_existing_org(self):
        """
        Test creating a new user, adding them to an existing org
        in the process.
        """
        org, _, _ = create_organization(self.admin_user, name="Existing Org")
        data = {
            "first_name": "New",
            "last_name": "User",
            "email": "new_user@seed.test",
            "role": "member",
            "access_level_instance_id": org.root.id,
        }

        res = self._post_json(self.add_user_url + f"?organization_id={org.pk}", data)
        self.assertEqual(res.body["status"], "success")
        user = User.objects.get(username=data["email"])
        self.assertEqual(user.email, data["email"])

        # the user should be a member of the existing org
        self.assertTrue(user in org.users.all())

        # Since this is the only user, it's automatically the owner.
        self.assertTrue(self._is_org_owner(self.admin_user, org))
        self.assertEqual(Organization.objects.count(), 1)

    def test_add_owner_existing_org_to_non_root(self):
        org, _, _ = create_organization(self.admin_user, name="Existing Org")
        org.access_level_names += ["2nd gen", "3rd_gen"]
        org.save()
        child = org.add_new_access_level_instance(org.root.id, "child")

        data = {
            "first_name": "New",
            "last_name": "User",
            "email": "new_user@seed.test",
            "role": "owner",
            "access_level_instance_id": child.id,
        }

        res = self._post_json(self.add_user_url + f"?organization_id={org.pk}", data)
        self.assertEqual(res.body["status"], "error")

    def test_add_user_new_org(self):
        """
        Create a new user and a new org at the same time.
        """
        org, _, _ = create_organization(self.user, "test-organization-a")
        data = {
            "org_name": "New Org",
            "first_name": "New",
            "last_name": "Owner",
            "organization_id": org.id,
            "email": "new_owner@seed.test",
        }
        res = self._post_json(self.add_user_url, data)
        self.assertEqual(res.body["status"], "success")
        user = User.objects.get(username=data["email"])
        self.assertEqual(user.email, data["email"])

        # new user should be member, admin and owner of new org
        org = Organization.objects.get(name="New Org")
        self.assertTrue(user in org.users.all())
        self.assertTrue(self._is_org_owner(user, org))

    def test_add_user_no_org(self):
        """
        Should not be able to create a new user without either
        selecting or creating an org at the same time.
        """
        data = {"first_name": "New", "last_name": "User", "email": "bad_user@seed.test"}
        res = self._post_json(self.add_user_url, data)
        self.assertEqual(res.body["status"], "error")

        self.assertFalse(User.objects.filter(username=data["email"]).exists())
        self.assertFalse(User.objects.filter(email=data["email"]).exists())

    def test_add_user_to_missing_org(self):
        """Superusers skip the org lookup in `has_perm`, so the view reports a missing org itself"""
        data = {"first_name": "New", "last_name": "User", "email": "new_user@seed.test", "access_level_instance_id": 1}
        missing_id = (Organization.objects.order_by("-pk").values_list("pk", flat=True).first() or 0) + 1000
        for org_id in (missing_id, "abc"):
            with self.subTest(org_id=org_id):
                res = self._post_json(self.add_user_url + f"?organization_id={org_id}", data)
                self.assertEqual(res.status_code, 404)
                self.assertEqual(res.body, {"status": "error", "message": "Organization does not exist"})

        self.assertFalse(User.objects.filter(username=data["email"]).exists())

    def test_add_org_column_name(self):
        """
        An org's first access level is named after the org, so naming an org after a column is rejected, not a 500
        """
        for org_name in ["UBID", "City", "pm_property_id"]:
            res = self._post_json(self.add_org_url, {"user_id": self.admin_user.pk, "organization_name": org_name})
            self.assertEqual(res.status_code, 400)
            self.assertEqual(res.body, {"status": "error", "message": "Organization name cannot match a SEED column name"})

        self.assertEqual(Organization.objects.count(), 0)

        with pytest.raises(ValueError, match="cannot match a SEED column name"):
            create_organization(self.admin_user, "UBID")
        self.assertEqual(Organization.objects.count(), 0)

    def test_add_user_new_org_column_name(self):
        data = {"org_name": "UBID", "first_name": "New", "last_name": "Owner", "email": "new_owner@seed.test"}
        res = self._post_json(self.add_user_url, data)
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.body["message"], "Organization name cannot match a SEED column name")

        self.assertFalse(User.objects.filter(username=data["email"]).exists())
        self.assertEqual(Organization.objects.count(), 0)

    def test_add_sub_org_column_name(self):
        org, _, _ = create_organization(self.admin_user, "Parent Org")
        payload = {"sub_org_name": "State", "sub_org_owner_email": self.admin_user.email}
        res = self._post_json(reverse_lazy("api:v3:organizations-sub-org", args=[org.pk]), payload)
        self.assertEqual(res.body, {"status": "error", "message": "Organization name cannot match a SEED column name"})

        self.assertEqual(list(Organization.objects.values_list("name", flat=True)), ["Parent Org"])

        # the create_suborg_user command reports the rejection instead of claiming success
        with pytest.raises(CommandError, match="Organization name cannot match a SEED column name"):
            call_command("create_suborg_user", username=self.admin_user.username, parent_org="Parent Org", suborg="State")
        self.assertEqual(list(Organization.objects.values_list("name", flat=True)), ["Parent Org"])

    def test_signup_process(self):
        """
        Simulates the entire new user signup process, from initial
        account creation by an admin to receiving the signup email
        to confirming the account and setting a password.
        """
        org, _, _ = create_organization(self.user, "test-organization-a")
        data = {"first_name": "New", "last_name": "User", "email": "new_user@seed.test", "organization_id": org.id, "org_name": "New Org"}
        res = self._post_json(self.add_user_url, data)
        self.client.logout()  # stop being the admin user
        self.assertEqual(res.body["status"], "success")  # to help debug fails

        user = User.objects.get(email=data["email"])

        # user's password does not work yet
        self.assertFalse(user.has_usable_password())

        token = default_token_generator.make_token(user)
        signup_url = reverse("landing:signup", kwargs={"uidb64": urlsafe_base64_encode(force_bytes(user.pk)), "token": token})

        # make sure we sent an email to the right address
        # and it contains the signup url
        self.assertEqual(len(mail.outbox), 1)
        msg = mail.outbox[0]
        self.assertTrue(signup_url in msg.body)
        self.assertTrue(data["email"] in msg.to)

        # actually go to that url to make sure it works
        res = self.client.get(signup_url)
        self.assertEqual(res.status_code, 302)

        # post the new password
        password_post = {"new_password1": "newpassS2", "new_password2": "newpassS2"}

        set_password_url = reverse(
            "landing:signup", kwargs={"uidb64": urlsafe_base64_encode(force_bytes(user.pk)), "token": "set-password"}
        )
        res = self.client.post(set_password_url, data=password_post)

        # reload the user
        user = User.objects.get(pk=user.pk)

        # user is now has a working password
        self.assertTrue(user.has_usable_password())

    def test_org_added_email_uses_the_site_domain_not_the_host_header(self):
        site = Site.objects.get_current()
        site.domain = "seed.test"
        site.save()
        self.addCleanup(Site.objects.clear_cache)
        org, _, _ = create_organization(self.admin_user, "test-organization-a")

        url = reverse("api:v3:organization-users-add", args=[org.id, self.user.id])
        res = self.client.put(url, HTTP_HOST="attacker.example")

        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn(f"{settings.PROTOCOL}://seed.test", mail.outbox[0].body)
        self.assertNotIn("attacker.example", mail.outbox[0].body)

    def test_add_org_for_a_missing_user(self):
        res = self._post_json(self.add_org_url, {"user_id": User.objects.order_by("-pk").first().pk + 1000, "organization_name": "New Org"})

        self.assertEqual(res.status_code, 404)
        self.assertFalse(Organization.objects.filter(name="New Org").exists())

    def test_add_existing_user_to_new_org_emails_them_without_a_signup_link(self):
        data = {"org_name": "Brand New Org", "first_name": "Test", "last_name": "User", "email": self.user.email}
        res = self._post_json(self.add_user_url, data)

        self.assertEqual(res.body["status"], "success")
        self.assertTrue(self._is_org_owner(self.user, Organization.objects.get(name="Brand New Org")))
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].subject, "Your SEED account has been added to an organization")
        self.assertNotIn("/accounts/setup/", mail.outbox[0].body)

    def test_signup_link_uses_site_domain_not_request_host(self):
        # From the reporter's PR (SEED-platform/seed#5434): a superuser inviting a user into a new organization
        data = {"first_name": "New", "last_name": "User", "email": "new_user@seed.test", "org_name": "New Org"}
        res = self.client.post(self.add_user_url, json.dumps(data), content_type="application/json", HTTP_HOST="evil.example")
        self.assertEqual(res.status_code, 200, res.content)

        self.assertEqual(len(mail.outbox), 1)
        self.assertIn(f"://{Site.objects.get_current().domain}/", mail.outbox[0].body)
        self.assertNotIn("evil.example", mail.outbox[0].body)

    def test_signup_process_force_lowercase_email(self):
        """
        Simulates the signup and login forcing login username to lowercase
        """
        org, _, _ = create_organization(self.user, "test-organization-a")
        data = {
            "first_name": "New",
            "last_name": "User",
            "email": "New_Lower_User@testserver.com",
            "organization_id": org.id,
            "org_name": "New Org",
        }
        res = self._post_json(self.add_user_url, data)
        self.client.logout()  # stop being the admin user
        self.assertEqual(res.body["status"], "success")  # to help debug fails

        user = User.objects.get(email=data["email"])

        # user's password does not work yet
        self.assertFalse(user.has_usable_password())

        token = default_token_generator.make_token(user)
        signup_url = reverse("landing:signup", kwargs={"uidb64": urlsafe_base64_encode(force_bytes(user.pk)), "token": token})

        # make sure we sent an email to the right address
        # and it contains the signup url
        self.assertEqual(len(mail.outbox), 1)
        msg = mail.outbox[0]
        self.assertTrue(signup_url in msg.body)
        self.assertTrue(data["email"] in msg.to)

        # Follow link to be redirected to new password page
        res = self.client.get(signup_url, data)
        self.assertEqual(res.status_code, 302)

        # post the new password
        password_post = {"new_password1": "newpassS3", "new_password2": "newpassS3"}

        set_password_url = reverse(
            "landing:signup", kwargs={"uidb64": urlsafe_base64_encode(force_bytes(user.pk)), "token": "set-password"}
        )
        res = self.client.post(set_password_url, data=password_post)

        # reload the user
        user = User.objects.get(pk=user.pk)
        # user is now has a working password and lowercase username
        self.assertTrue(user.has_usable_password())
        self.assertEqual(user.email, data["email"])
        self.assertEqual(user.username, data["email"].lower())

        # test that login works
        resp = self.client.post(reverse("landing:login"), {"email": data["email"], "password": "newpassS3"})
        # good logins will have 302 and no content
        user = User.objects.get(pk=user.pk)
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp.content, b"")


class OwnerAddUserViewsTest(TestCase):
    def setUp(self):
        owner_details = {"username": "owner@testserver", "email": "owner@testserver", "password": "owner_passS1"}
        self.owner = User.objects.create_user(**owner_details)
        self.org, _, _ = create_organization(self.owner, "Owner Org")
        other_owner = User.objects.create_user(username="other_owner@seed.test", email="other_owner@seed.test", password="other_passS1")
        self.other_org, _, _ = create_organization(other_owner, "Other Org")
        self.client.login(**owner_details)

        self.add_user_url = reverse_lazy("api:v3:user-list")
        self.new_user_data = {"first_name": "New", "last_name": "User", "email": "new_user@seed.test", "role": "member"}

        site = Site.objects.get_current()
        site.domain = "seed.test"
        site.save()
        self.addCleanup(Site.objects.clear_cache)

    def _post_json(self, url, data, **extra):
        return self.client.post(url, json.dumps(data), content_type="application/json", **extra)

    def _invite(self, email, **extra):
        data = {**self.new_user_data, "email": email, "access_level_instance_id": self.org.root.id}
        res = self._post_json(self.add_user_url + f"?organization_id={self.org.id}", data, **extra)
        self.assertEqual(res.json()["status"], "success")
        return User.objects.get(username=email)

    def _emailed_signup_url(self, user, email=-1):
        """Return the signup URL and token in an invite email, checking that they're valid for the user on the Site"""
        match = re.search(r"\S*/accounts/setup/(?P<uidb64>[^/]+)/(?P<token>[^/]+)/", mail.outbox[email].body)
        assert match is not None
        self.assertTrue(match[0].startswith(f"{settings.PROTOCOL}://seed.test/"), match[0])
        self.assertEqual(urlsafe_base64_decode(match["uidb64"]).decode(), str(user.pk))
        self.assertTrue(default_token_generator.check_token(user, match["token"]))
        return match[0], match["token"]

    def test_invite_link_uses_the_site_domain_not_the_host_header(self):
        user = self._invite(self.new_user_data["email"], HTTP_HOST="attacker.example")

        self.assertEqual(len(mail.outbox), 1)
        self._emailed_signup_url(user)
        self.assertNotIn("attacker.example", mail.outbox[0].body)

    def test_invite_template_cannot_capture_the_signup_link_or_read_settings(self):
        self.org.new_user_email_content = (
            "Hi {{first_name}}, https://attacker.example/?t={{sign_up_link}} {{ sign_up_link|slice:'-10:' }}"
            ' {% load settings_value %}{% settings_value "SECRET_KEY" %}'
        )
        self.org.save()

        user = self._invite(self.new_user_data["email"])

        url, token = self._emailed_signup_url(user)
        # The link (or any part of its token) only appears on its own line
        self.assertEqual([line for line in mail.outbox[0].body.splitlines() if token[-10:] in line], [url])
        self.assertNotIn(settings.SECRET_KEY, mail.outbox[0].body)

    def test_invite_email_is_plain_text(self):
        # The owner's text and signature aren't HTML-escaped
        self.org.new_user_email_content = "Hi {{first_name}}, Tom & Jerry's team invited you: {{sign_up_link}}"
        self.org.new_user_email_signature = "R&D <team>"
        self.org.save()

        user = self._invite(self.new_user_data["email"])

        self._emailed_signup_url(user)
        body = mail.outbox[0].body
        self.assertTrue(body.startswith("Hi New, Tom & Jerry's team invited you: \n"), body)
        self.assertTrue(body.endswith("\n\nR&D <team>"), body)

    def test_reinviting_a_pending_account_keeps_its_earlier_signup_link_valid(self):
        user = self._invite(self.new_user_data["email"])
        _, first_token = self._emailed_signup_url(user)

        other_data = {**self.new_user_data, "access_level_instance_id": self.other_org.root.id}
        self.client.force_login(User.objects.get(username="other_owner@seed.test"))
        self._post_json(self.add_user_url + f"?organization_id={self.other_org.id}", other_data)

        user.refresh_from_db()
        self.assertEqual(len(mail.outbox), 2)
        self.assertTrue(default_token_generator.check_token(user, first_token))

    def test_creating_an_org_for_another_user_is_rejected_whether_or_not_they_exist(self):
        add_org_url = reverse_lazy("api:v3:organizations-list")
        missing_id = User.objects.order_by("-pk").first().pk + 1000

        responses = [
            self._post_json(add_org_url, {"user_id": user_id, "organization_name": f"Org {user_id}"})
            for user_id in (User.objects.get(username="other_owner@seed.test").pk, missing_id)
        ]

        self.assertEqual([res.status_code for res in responses], [403, 403])
        self.assertEqual(responses[0].json(), responses[1].json())
        self.assertFalse(Organization.objects.filter(name__startswith="Org ").exists())

    def test_reset_all_passwords_skips_superusers_and_members_of_other_orgs(self):
        # Valid email addresses, since password reset skips invalid ones (e.g., "@testserver")
        requester, member, elsewhere = (
            User.objects.create_user(username=f"{name}@seed.test", email=f"{name}@seed.test", password=f"{name}_passS1")
            for name in ("requester", "member", "elsewhere")
        )
        superuser = User.objects.create_superuser(username="super@seed.test", email="super@seed.test", password="super_passS1")
        org, _, _ = create_organization(requester, "Reset Org")
        for user in (member, elsewhere, superuser):
            org.add_member(user, org.root.id, ROLE_OWNER)
        self.other_org.add_member(elsewhere, self.other_org.root.id, ROLE_OWNER)
        self.client.force_login(requester)

        res = self.client.post(reverse("api:v3:organizations-reset-all-passwords", args=[org.id]))

        self.assertEqual(res.status_code, 200)
        self.assertEqual(
            res.json()["message"], "Reset 2 passwords. Skipped 2 superusers or members of other organizations, who can reset their own"
        )
        # Only the accounts that belong to this organization alone are reset, including the requester's
        self.assertEqual(sorted(address for msg in mail.outbox for address in msg.to), [member.email, requester.email])
        self.assertFalse(User.objects.get(pk=member.pk).check_password("member_passS1"))
        self.assertTrue(User.objects.get(pk=elsewhere.pk).check_password("elsewhere_passS1"))
        self.assertTrue(User.objects.get(pk=superuser.pk).check_password("super_passS1"))

    def test_owners_cannot_reactivate_a_deactivated_account(self):
        deactivated = User.objects.get(username="other_owner@seed.test")
        deactivated.deactivate_user()

        data = {**self.new_user_data, "email": deactivated.email, "access_level_instance_id": self.org.root.id}
        res = self._post_json(self.add_user_url + f"?organization_id={self.org.id}", data)

        self.assertEqual(res.status_code, 403)
        deactivated.refresh_from_db()
        self.assertFalse(deactivated.is_active)
        self.assertTrue(deactivated.check_password("other_passS1"))
        self.assertFalse(OrganizationUser.objects.filter(organization=self.org, user=deactivated).exists())
        self.assertEqual(len(mail.outbox), 0)

    def test_rejected_invite_still_clears_an_unverified_accounts_password(self):
        User.objects.create_user(username="unverified@seed.test", email="unverified@seed.test", password="squatter_passS1", is_active=False)
        self.org.access_level_names = ["root", "child"]
        self.org.save()
        child = self.org.add_new_access_level_instance(self.org.root.id, "child")

        # Owners must be at the root, so adding one to a child is rejected after `add_member` reactivates the account
        data = {**self.new_user_data, "email": "unverified@seed.test", "role": "owner", "access_level_instance_id": child.id}
        res = self._post_json(self.add_user_url + f"?organization_id={self.org.id}", data)

        self.assertEqual(res.status_code, 400)
        self.assertFalse(User.objects.get(username="unverified@seed.test").has_usable_password())

    def test_inviting_an_account_in_use_does_not_email_a_signup_link(self):
        existing = User.objects.get(username="other_owner@seed.test")

        user = self._invite(existing.email)

        self.assertTrue(OrganizationUser.objects.filter(organization=self.org, user=user).exists())
        self.assertTrue(user.check_password("other_passS1"))
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].subject, "Your SEED account has been added to an organization")
        self.assertNotIn("/accounts/setup/", mail.outbox[0].body)

    def test_inviting_an_unverified_account_clears_its_password(self):
        # e.g., a self-registration that was never activated, whose password anyone could have chosen
        User.objects.create_user(username="unverified@seed.test", email="unverified@seed.test", password="squatter_passS1", is_active=False)

        user = self._invite("unverified@seed.test")

        self.assertFalse(user.has_usable_password())
        self._emailed_signup_url(user)

    def test_owner_add_user_to_own_org(self):
        data = {**self.new_user_data, "access_level_instance_id": self.org.root.id}
        res = self._post_json(self.add_user_url + f"?organization_id={self.org.id}", data)

        self.assertEqual(res.json()["status"], "success")
        self.assertTrue(OrganizationUser.objects.filter(organization=self.org, user__username=data["email"]).exists())

    def test_owner_cannot_add_user_with_access_level_instance_of_another_org(self):
        data = {**self.new_user_data, "access_level_instance_id": self.other_org.root.id}
        res = self._post_json(self.add_user_url + f"?organization_id={self.org.id}", data)

        self.assertEqual(res.status_code, 400)
        self.assertFalse(OrganizationUser.objects.filter(user__username=data["email"]).exists())

    def test_owner_cannot_add_user_to_another_org(self):
        # conflicting `organization` and `organization_id` params are rejected, since views may read either
        data = {**self.new_user_data, "email": self.owner.email, "role": "owner", "access_level_instance_id": self.other_org.root.id}
        res = self._post_json(self.add_user_url + f"?organization={self.org.id}&organization_id={self.other_org.id}", data)

        self.assertEqual(res.status_code, 403)
        self.assertFalse(OrganizationUser.objects.filter(organization=self.other_org, user=self.owner).exists())

    def test_owner_cannot_create_org_with_body_organization_id(self):
        # `has_perm` authorizes the owner by the body `organization_id`, but only superusers can create organizations
        data = {**self.new_user_data, "org_name": "New Org", "organization_id": self.org.id}
        res = self._post_json(self.add_user_url, data)

        self.assertEqual(res.status_code, 403)
        self.assertFalse(Organization.objects.filter(name="New Org").exists())
        self.assertFalse(User.objects.filter(username=data["email"]).exists())

    def test_rejected_add_user_does_not_create_user(self):
        self.org.access_level_names = ["root", "child"]
        self.org.save()
        child = self.org.add_new_access_level_instance(self.org.root.id, "child")
        for data in (
            {**self.new_user_data, "role": "not_a_role", "access_level_instance_id": self.org.root.id},
            {**self.new_user_data, "access_level_instance_id": self.other_org.root.id},
            {**self.new_user_data, "role": "owner", "access_level_instance_id": child.id},
        ):
            res = self._post_json(self.add_user_url + f"?organization_id={self.org.id}", data)
            self.assertEqual(res.status_code, 400)

        self.assertFalse(User.objects.filter(username=self.new_user_data["email"]).exists())

        # the user can still be added afterwards, with their details
        data = {**self.new_user_data, "access_level_instance_id": child.id}
        res = self._post_json(self.add_user_url + f"?organization_id={self.org.id}", data)
        self.assertEqual(res.json()["status"], "success")
        user = User.objects.get(username=data["email"])
        self.assertEqual((user.first_name, user.last_name), ("New", "User"))
        self.assertTrue(OrganizationUser.objects.filter(organization=self.org, user=user, access_level_instance=child).exists())

    def test_invalid_user_details_are_rejected_before_anything_is_created(self):
        url = self.add_user_url + f"?organization_id={self.org.id}"
        data = {**self.new_user_data, "access_level_instance_id": self.org.root.id}
        for invalid, message in (
            ({**data, "last_name": "x" * 31}, "Last name: Ensure this field has no more than 30 characters."),
            ({**data, "email": "not-an-email"}, "Email address: Enter a valid email address."),
            ({key: value for key, value in data.items() if key != "first_name"}, "First name: This field is required."),
            ({key: value for key, value in data.items() if key != "email"}, "Email address: This field is required."),
            ([data], "Invalid data. Expected a dictionary, but got list."),
        ):
            with self.subTest(invalid=invalid):
                res = self._post_json(url, invalid)
                self.assertEqual(res.status_code, 400)
                self.assertEqual(res.json()["status"], "error")
                self.assertEqual(res.json()["message"], message)

        self.assertFalse(User.objects.filter(username__in=[data["email"], "not-an-email"]).exists())
        self.assertEqual(OrganizationUser.objects.filter(organization=self.org).count(), 1)
        self.assertEqual(len(mail.outbox), 0)

        # a corrected request creates the user with their details and invites them
        res = self._post_json(url, data)
        self.assertEqual(res.json()["status"], "success")
        user = User.objects.get(username=data["email"])
        self.assertEqual((user.first_name, user.last_name, user.email), ("New", "User", data["email"]))
        self.assertEqual(mail.outbox[-1].to, [data["email"]])

    def test_malformed_access_level_instance_ids_are_rejected(self):
        url = self.add_user_url + f"?organization_id={self.org.id}"
        for access_level_instance_id in ("abc", [self.org.root.id], {"id": self.org.root.id}):
            with self.subTest(access_level_instance_id=access_level_instance_id):
                res = self._post_json(url, {**self.new_user_data, "access_level_instance_id": access_level_instance_id})
                self.assertEqual(res.status_code, 400)
                self.assertEqual(res.json(), {"status": "error", "message": "No such access_level_instance"})

        self.assertFalse(User.objects.filter(username=self.new_user_data["email"]).exists())

    def test_reinviting_a_partly_created_member_fills_in_their_missing_details(self):
        # e.g., a member whose creation failed after they were added to the org, before their details were saved
        partial = User.objects.create_user(username=self.new_user_data["email"])
        partial.set_unusable_password()
        partial.save()
        self.org.add_member(partial, self.org.root.id)

        user = self._invite(self.new_user_data["email"])

        self.assertEqual((user.first_name, user.last_name, user.email), ("New", "User", self.new_user_data["email"]))
        self.assertEqual(mail.outbox[-1].to, [self.new_user_data["email"]])
        self._emailed_signup_url(user)

    def test_reinviting_a_pending_account_keeps_its_details(self):
        self._invite(self.new_user_data["email"])

        data = {**self.new_user_data, "first_name": "Other", "last_name": "Name", "access_level_instance_id": self.org.root.id}
        res = self._post_json(self.add_user_url + f"?organization_id={self.org.id}", data)

        self.assertEqual(res.json()["status"], "success")
        user = User.objects.get(username=self.new_user_data["email"])
        self.assertEqual((user.first_name, user.last_name), ("New", "User"))

    def test_existing_account_with_a_single_label_domain_can_be_added(self):
        User.objects.create_user(username="jane@corp", email="jane@corp", password="jane_passS1")

        user = self._invite("jane@corp")

        self.assertTrue(OrganizationUser.objects.filter(user=user, organization=self.org).exists())


class UpdateSiteCommandTest(TestCase):
    def setUp(self):
        self.addCleanup(Site.objects.clear_cache)
        self.original = Site.objects.values_list("domain", "name").get()

    def test_update_site(self):
        stdout = io.StringIO()
        call_command("update_site", domain="seed.test:8443", name="SEED", stdout=stdout)

        self.assertEqual(Site.objects.values_list("domain", "name").get(), ("seed.test:8443", "SEED"))
        self.assertIn("seed.test:8443 (SEED)", stdout.getvalue())

    def test_update_site_rejects_invalid_arguments(self):
        for kwargs, message in (
            ({}, "Provide --domain, --name, or both"),
            ({"domain": "https://seed.test/"}, "The domain must be a host name, not a URL"),
            ({"domain": "seed .test"}, "The domain name cannot contain any spaces or tabs."),
        ):
            with self.subTest(**kwargs), self.assertRaisesMessage(CommandError, message):
                call_command("update_site", **kwargs)

        self.assertEqual(Site.objects.values_list("domain", "name").get(), self.original)

    def test_update_site_requires_exactly_one_site(self):
        other = Site.objects.create(domain="other.test", name="Other")

        with self.assertRaisesMessage(CommandError, "Expected one site, but found 2"):
            call_command("update_site", domain="seed.test")

        self.assertEqual(Site.objects.exclude(pk=other.pk).values_list("domain", "name").get(), self.original)
