"""Nobody removes a request from the trash by hand (to-do 35, 97).

The trash keeps requests until the automatic clean-up; the trash screens
offer only "Restore".
"""

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import NoReverseMatch, reverse

from crm.zetom import models as zm

User = get_user_model()

DOC = {
    "first_name": "Jan",
    "last_name": "Kowalski",
    "phone": "+48501600300",
    "email": "jan@client.pl",
    "departments": ["DEPARTMENT_0"],
}


# claude
class TrashHasNoManualDeleteTests(TestCase):
    def setUp(self):
        self.boss = User.objects.create_superuser("boss", "boss@zetom.pl", "x")
        self.client.force_login(self.boss)

    def _trashed(self, model):
        obj = model.objects.create(**DOC)
        obj.delete()
        return obj

    def test_no_hard_delete_route(self):
        for name in (
            "admin:zetom_deletedrequest_hard_delete",
            "admin:zetom_deletedvalidationrequest_hard_delete",
        ):
            with self.subTest(name), self.assertRaises(NoReverseMatch):
                reverse(name, args=[1])

    def test_post_to_old_address_keeps_the_request(self):
        for model, admin_name in (
            (zm.RequestMain, "deletedrequest"),
            (zm.RequestNull, "deletedvalidationrequest"),
        ):
            with self.subTest(admin_name):
                obj = self._trashed(model)
                url = (
                    reverse(f"admin:zetom_{admin_name}_changelist")
                    + f"{obj.pk}/hard-delete/"
                )
                self.client.post(url)
                self.assertTrue(model.all_objects.filter(pk=obj.pk).exists())

    def test_trash_screen_offers_only_restore(self):
        for model, admin_name in (
            (zm.RequestMain, "deletedrequest"),
            (zm.RequestNull, "deletedvalidationrequest"),
        ):
            with self.subTest(admin_name):
                obj = self._trashed(model)
                response = self.client.get(
                    reverse(f"admin:zetom_{admin_name}_change", args=[obj.pk])
                )
                self.assertEqual(response.status_code, 200)
                self.assertNotContains(response, "hard-delete")
                self.assertNotContains(response, "Hard delete")
