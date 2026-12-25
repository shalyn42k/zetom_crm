# claude
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from crm.notification.services.request_mail import document_code
from crm.zetom.models import Oferta, RequestMain, Wniosek, Zlecenie

User = get_user_model()

DOC = {
    "first_name": "Jan", "last_name": "Kowalski",
    "phone": "+48501600300", "email": "jan@client.pl", "company_name": "Acme",
}


class DocumentWindowTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="spec", password="x", is_staff=True)
        self.parent = RequestMain.objects.create(**DOC)
        self.oferta = Oferta.objects.create(
            from_main=self.parent, price="1200.00", notes="Two audits", departments=["DEPARTMENT_0"], **DOC,
        )
        self.zlecenie = Zlecenie.objects.create(from_main=self.parent, **DOC)
        self.wniosek = Wniosek.objects.create(from_main=self.parent, application_number="W/1/2026", **DOC)
        for obj in (self.parent, self.oferta, self.zlecenie, self.wniosek):
            obj.assigned_to.add(self.user)
        self.client.force_login(self.user)

    def _change(self, obj):
        return self.client.get(reverse(f"admin:zetom_{type(obj).__name__.lower()}_change", args=[obj.pk]))

    def test_oferta_window_has_preview_and_print(self):
        response = self._change(self.oferta)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "de-paper")
        self.assertContains(response, document_code(self.oferta))
        self.assertContains(response, 'data-de-field="offer_number"')
        self.assertContains(response, "data-de-items-body")
        self.assertContains(response, reverse("admin:zetom_oferta_print", args=[self.oferta.pk]))
        self.assertContains(response, reverse("admin:zetom_oferta_mark_done", args=[self.oferta.pk]))
        self.assertContains(response, reverse("admin:zetom_requestmain_change", args=[self.parent.pk]))

    def test_form_shows_only_template_and_client_fields(self):
        response = self._change(self.oferta)
        rendered = {f for fs in response.context["adminform"] for line in fs for f in line.fields}
        self.assertTrue({"offer_number", "offer_date", "inquiry_channel", "inquiry_date", "subject", "payment_terms",
                         "notes", "first_name", "company_nip", "email", "phone"} <= rendered)
        self.assertNotIn("price", rendered)  # computed from the items
        self.assertTrue(rendered.isdisjoint({"departments", "assigned_to", "source", "from_main"}))

    def test_zlecenie_has_no_manual_done(self):
        response = self._change(self.zlecenie)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-de-field="deadline"')
        self.assertNotContains(response, "mark-done")

    def test_wniosek_shows_application_number(self):
        response = self._change(self.wniosek)
        self.assertContains(response, "W/1/2026")
        self.assertContains(response, 'data-de-field="application_number"')

    def test_save_still_works(self):
        url = reverse("admin:zetom_oferta_change", args=[self.oferta.pk])
        response = self.client.post(url, {
            "offer_number": "", "offer_date": "", "subject": "wzorcowania", "inquiry_channel": "email", "inquiry_date": "2025-10-28",
            "extra_costs": "150", "vat_rate": "23", "place_of_work": "w miejscu użytkowania",
            "completion_term": "listopad 2025 r.", "confirmation_document": "Świadectwo", "payment_terms": "14 dni",
            "notes": "Updated", "first_name": "Jan", "last_name": "Kowalski",
            "company_name": "Acme", "company_nip": "", "email": "jan@client.pl", "phone": "+48501600300",
            "items-TOTAL_FORMS": "1", "items-INITIAL_FORMS": "0", "items-MIN_NUM_FORMS": "0", "items-MAX_NUM_FORMS": "1000",
            "items-0-name": "Maszyna wytrzymałościowa", "items-0-details": "zakres 500kN", "items-0-norm": "PN-EN ISO 7500-1",
            "items-0-quantity": "1", "items-0-unit_price": "1200",
            "_continue": "1",
        })
        self.assertEqual(response.status_code, 302, response.content[:3000])
        self.oferta.refresh_from_db()
        self.assertEqual(self.oferta.items.count(), 1)
        self.assertEqual(str(self.oferta.price), "1350.00")  # 1200 + 150 extra, net
        self.assertEqual(self.oferta.notes, "Updated")
        self.assertTrue(self.oferta.offer_number.startswith(f"LTO/{self.oferta.pk}/"))
        self.assertIsNotNone(self.oferta.offer_date)
        self.assertEqual(str(self.oferta.inquiry_date), "2025-10-28")
        # fields no longer on the form keep their values
        self.assertEqual(self.oferta.departments, ["DEPARTMENT_0"])
        self.assertEqual(list(self.oferta.assigned_to.all()), [self.user])

    def test_print_page(self):
        response = self.client.get(reverse("admin:zetom_oferta_print", args=[self.oferta.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, document_code(self.oferta))
        self.assertContains(response, "window.print()")
        self.assertContains(response, "Oferta numer")
        self.assertContains(response, "Warunki płatności")

    def test_print_page_hidden_document_is_404(self):
        stranger = User.objects.create_user(username="stranger", password="x", is_staff=True)
        hidden = Oferta.objects.create(**DOC)
        hidden.assigned_to.add(stranger)
        response = self.client.get(reverse("admin:zetom_oferta_print", args=[hidden.pk]))
        self.assertEqual(response.status_code, 404)

    def test_add_view_still_renders(self):
        response = self.client.get(reverse("admin:zetom_oferta_add"))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "de-paper")


# claude
class DocumentFilesTests(TestCase):
    def setUp(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        self.Upload = SimpleUploadedFile
        self.user = User.objects.create_user(username="spec", password="x", is_staff=True)
        self.oferta = Oferta.objects.create(**DOC)
        self.oferta.assigned_to.add(self.user)
        self.client.force_login(self.user)

    def tearDown(self):
        from crm.zetom.models import RequestAttachment
        for att in RequestAttachment.objects.all():
            att.file.delete(save=False)

    def test_upload_list_download_delete(self):
        from crm.zetom.models import RequestAttachment

        self.client.post(
            reverse("admin:zetom_oferta_upload_files", args=[self.oferta.pk]),
            {"files": [self.Upload("kosztorys.txt", b"draft")]},
        )
        att = RequestAttachment.objects.get(oferta=self.oferta)
        self.assertEqual(att.uploaded_by, self.user)
        page = self.client.get(reverse("admin:zetom_oferta_change", args=[self.oferta.pk]))
        self.assertContains(page, att.download_url)
        download = self.client.get(att.download_url)
        self.assertEqual(download.status_code, 200)
        self.assertEqual(b"".join(download.streaming_content), b"draft")
        self.client.post(reverse("admin:zetom_oferta_delete_file", args=[self.oferta.pk, att.pk]))
        self.assertFalse(RequestAttachment.objects.exists())

    def test_create_document_saves_a_version(self):
        from crm.zetom.models import RequestAttachment

        url = reverse("admin:zetom_oferta_create_document", args=[self.oferta.pk])
        self.client.post(url)
        self.client.post(url)
        names = sorted(a.display_name for a in RequestAttachment.objects.filter(oferta=self.oferta))
        code = document_code(self.oferta).lower()
        self.assertEqual(names, [f"{code}-v1.pdf", f"{code}-v2.pdf"])
        # claude — saved as a real PDF now (was the .html sheet)
        content = RequestAttachment.objects.first().file.read()
        self.assertTrue(content.startswith(b"%PDF"))

    def test_download_needs_visibility(self):
        from crm.zetom.models import RequestAttachment

        att = RequestAttachment.objects.create(oferta=self.oferta, file=self.Upload("x.txt", b"x"), uploaded_by=self.user)
        stranger = User.objects.create_user(username="stranger", password="x", is_staff=True)
        self.client.force_login(stranger)
        self.assertEqual(self.client.get(att.download_url).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get(att.download_url).status_code, 302)  # to login

    def test_upload_rejected_without_change_permission(self):
        from crm.users.models import Role
        Role.objects.get(code="specialist").permissions.filter(code="edit_requests").delete()
        response = self.client.post(
            reverse("admin:zetom_oferta_upload_files", args=[self.oferta.pk]),
            {"files": [self.Upload("a.txt", b"a")]},
        )
        self.assertEqual(response.status_code, 403)


# claude
class OfertaTotalsTests(TestCase):
    def test_totals_and_vat(self):
        from decimal import Decimal

        from crm.zetom.models import OfertaItem
        o = Oferta.objects.create(extra_costs=Decimal("150"), vat_rate=23, **DOC)
        OfertaItem.objects.create(oferta=o, name="A", quantity=2, unit_price=Decimal("600"))
        OfertaItem.objects.create(oferta=o, name="B", quantity=1, unit_price=None)
        self.assertEqual(o.items_total, Decimal("1200"))
        self.assertEqual(o.net_total, Decimal("1350"))
        self.assertEqual(o.vat_amount, Decimal("310.50"))
        self.assertEqual(o.gross_total, Decimal("1660.50"))


# claude
class OfertaWindowOptimisedTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser("boss", "b@zetom.pl", "x")
        self.client.force_login(self.user)
        import datetime
        self.o = Oferta.objects.create(offer_number="LTO/987/2025-10", inquiry_channel="phone",
                                       inquiry_date=datetime.date(2025, 10, 28), **DOC)

    def test_dates_use_calendar_and_header_shows_offer_number(self):
        html = self.client.get(reverse("admin:zetom_oferta_change", args=[self.o.pk])).content.decode()
        # claude — the order of the sheet, whatever the browser's language is
        self.assertNotIn('type="date"', html)
        self.assertIn('name="offer_date"', html)
        self.assertIn('name="inquiry_date" value="28.10.2025"', html)
        self.assertRegex(html, r"(?s)<h1>.*?Offer LTO/987/2025-10\s*</h1>")
        self.assertIn("zapytanie telefoniczne", html)  # Polish phrase on the sheet
        self.assertIn("28.10.2025", html)


# claude
class OfertaSheetAndDownloadTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="spec2", password="x", is_staff=True, first_name="Jan", last_name="Kowalski")
        self.oferta = Oferta.objects.create(offer_number="LTO/987/2025-10", **DOC)
        self.oferta.assigned_to.add(self.user)
        self.client.force_login(self.user)

    def tearDown(self):
        from crm.zetom.models import RequestAttachment
        for att in RequestAttachment.objects.all():
            att.file.delete(save=False)

    def test_download_pdf(self):
        from crm.zetom.models import RequestAttachment

        response = self.client.get(reverse("admin:zetom_oferta_download_pdf", args=[self.oferta.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertTrue(response["Content-Disposition"].startswith("attachment"))
        self.assertNotIn("-v1", response["Content-Disposition"])
        self.assertTrue(response.content.startswith(b"%PDF"))
        self.assertFalse(RequestAttachment.objects.exists())

    def test_window_preview_has_signer_and_footer(self):
        # the preview is included with explicit variables: signer and company must be passed
        page = self.client.get(reverse("admin:zetom_oferta_change", args=[self.oferta.pk]))
        self.assertContains(page, "Sprawę prowadzi")
        from django.conf import settings
        self.assertContains(page, f"REGON {settings.COMPANY_SIGNATURE['regon']}")
        self.assertContains(page, "Jan Kowalski")

    def test_download_pdf_button_in_window(self):
        page = self.client.get(reverse("admin:zetom_oferta_change", args=[self.oferta.pk]))
        self.assertContains(page, reverse("admin:zetom_oferta_download_pdf", args=[self.oferta.pk]))

    def test_download_pdf_needs_view_permission(self):
        from crm.users.models import Role
        Role.objects.get(code="specialist").permissions.filter(code="view_requests").delete()
        response = self.client.get(reverse("admin:zetom_oferta_download_pdf", args=[self.oferta.pk]))
        self.assertEqual(response.status_code, 403)

    def test_sheet_follows_of01(self):
        from django.conf import settings

        response = self.client.get(reverse("admin:zetom_oferta_print", args=[self.oferta.pk]))
        co = settings.COMPANY_SIGNATURE
        for text in ("Sprawę prowadzi", "Ważność oferty :", "3 miesiące", "W zamówieniu prosimy o podanie numeru naszej oferty",
                     "ZAKRES AKREDYTACJI", co["nip"], co["regon"], "wraz ze Świadectwem", "/szt.", "Jan Kowalski"):
            self.assertContains(response, text)
        self.assertNotContains(response, "Cena jedn. netto")

    def test_mail_signature_keeps_sender_email(self):
        from crm.zetom.admin.document_window import signature, signature_text

        self.user.email = "jan@zetom.pl"
        sig = signature(self.user)
        self.assertEqual(sig["email"], "jan@zetom.pl")
        self.assertIn("e-mail: jan@zetom.pl", signature_text(sig))
        self.assertNotIn("biuro@zetom.eu", signature_text(sig))

    def test_download_pdf_error_redirects_back(self):
        from unittest.mock import patch

        from crm.zetom.admin.document_window import DocumentPdfError

        with patch("crm.zetom.admin.document_window.document_pdf", side_effect=DocumentPdfError("x")):
            response = self.client.get(reverse("admin:zetom_oferta_download_pdf", args=[self.oferta.pk]))
        self.assertRedirects(response, reverse("admin:zetom_oferta_change", args=[self.oferta.pk]),
                             fetch_redirect_response=False)


# claude
class OfertaSheetLayoutTests(TestCase):
    """The offer sheet is a full A4 page: footer glued to the bottom, nothing
    runs under it, nothing is cut off. Checked on WeasyPrint's own layout."""

    MM = 25.4 / 96  # WeasyPrint boxes are in CSS px

    def setUp(self):
        self.user = User.objects.create_user(
            username="layout", password="x", is_staff=True, first_name="Jan", last_name="Kowalski",
        )

    def _paper(self, items, **fields):
        from crm.zetom.admin.document_window import document_context
        from crm.zetom.models import OfertaItem

        oferta = Oferta.objects.create(offer_number="LTO/1/2026", **DOC, **fields)
        for i in range(items):
            OfertaItem.objects.create(
                oferta=oferta, position=i, name=f"Przyrząd nr {i + 1}", details="Zakres: 0–100 kN.",
                norm="wg PN-EN ISO 376; 2011", quantity=1, unit_price=Decimal("150.00"),
            )
        return document_context(oferta, self.user)

    def _pages(self, paper):
        from weasyprint import HTML

        from crm.zetom.admin.document_window import pdf_url_fetcher, standalone_sheet

        return HTML(string=standalone_sheet(paper), url_fetcher=pdf_url_fetcher()).render().pages

    def _walk(self, box):
        yield box
        for child in getattr(box, "children", None) or []:
            yield from self._walk(child)

    def _find(self, page, css_class):
        for box in self._walk(page._page_box):
            element = getattr(box, "element", None)
            if element is not None and css_class in (element.get("class") or "").split():
                return box
        self.fail(f"no .{css_class} on the page")

    def _assert_footer_at_bottom(self, page):
        foot = self._find(page, "of-foot")
        foot_top = foot.position_y * self.MM
        foot_bottom = (foot.position_y + foot.height) * self.MM
        self.assertGreater(foot_bottom, 297 - 15)
        self.assertLessEqual(foot_bottom, 297.5)
        # the text (html root box) ends at or above the footer's top edge (a full page ends exactly on it)
        root = next(b for b in page._page_box.children if getattr(b, "element_tag", "") == "html")
        self.assertLessEqual((root.position_y + root.height) * self.MM, foot_top + 0.01)

    def test_one_item_is_one_page_with_footer_at_bottom(self):
        pages = self._pages(self._paper(1))
        self.assertEqual(len(pages), 1)
        self._assert_footer_at_bottom(pages[0])

    # claude — the table footer is laid out as a plain row group (not repeated per page): on a short offer
    # "Razem" still comes right after "Koszty dodatkowe", on the same page as the table
    def test_one_item_razem_after_extra_costs_on_same_page(self):
        pages = self._pages(self._paper(1))
        self.assertEqual(len(pages), 1)
        rows = self._item_rows_by_page(pages)[0]
        self.assertEqual(len(rows), 3)  # item, extra costs, Razem
        self.assertIn("of-extra", (rows[1].get("class") or "").split())
        self.assertTrue(any("of-total" in (td.get("class") or "").split() for td in rows[2]))

    def test_eight_items_footer_at_bottom_and_nothing_lost(self):
        paper = self._paper(8)
        pages = self._pages(paper)
        # 8 items with details do not fit one A4 page: two pages, footer on each
        self.assertEqual(len(pages), 2)
        for page in pages:
            self._assert_footer_at_bottom(page)
        from crm.zetom.admin.document_window import standalone_sheet

        html = standalone_sheet(paper)
        for n in range(1, 9):
            self.assertIn(f"Przyrząd nr {n}", html)

    def _item_rows_by_page(self, pages):
        """Per page: the .of-table tbody rows (tr) laid out there, by source element (the header row, th cells, repeats
        on every page by design, so it is left out)."""
        result = []
        for page in pages:
            rows = [
                box.element
                for box in self._walk(page._page_box)
                if getattr(box, "element_tag", "") == "tr"
                and getattr(box, "element", None) is not None
                and len(box.element) and box.element[0].tag == "td"
            ]
            result.append(rows)
        return result

    def test_fifteen_items_footer_on_every_page_rows_not_split(self):
        paper = self._paper(15)
        pages = self._pages(paper)
        self.assertEqual(len(pages), 2)
        for page in pages:
            self._assert_footer_at_bottom(page)
        by_page = self._item_rows_by_page(pages)
        seen = set()
        for rows in by_page:
            for row in rows:
                # a row laid out on two pages would be a split row
                self.assertNotIn(row, seen)
                seen.add(row)
        # 15 items + the extra costs row + the "Razem" row, each laid out once (a table footer
        # repeated on every page would show up twice and fail above)
        self.assertEqual(len(seen), 17)

    def test_only_first_page_has_services_column_and_side_strip(self):
        pages = self._pages(self._paper(15))
        self.assertGreaterEqual(len(pages), 2)
        self._find(pages[0], "of-services")
        self._find(pages[0], "of-side")
        for css_class in ("of-services", "of-side"):
            with self.assertRaises(AssertionError):
                self._find(pages[1], css_class)
        self._find(pages[1], "of-foot")

    def test_pl_amount_negative(self):
        from crm.zetom.templatetags.oferta_format import pl_amount

        self.assertEqual(pl_amount(Decimal("-1234.5")), "-1.234,50")
        self.assertEqual(pl_amount(-1234.5), "-1.234,50")

    def test_pl_amount_filter(self):
        from crm.zetom.templatetags.oferta_format import pl_amount

        self.assertEqual(pl_amount(1250), "1.250,00")
        self.assertEqual(pl_amount(Decimal("1234567.5")), "1.234.567,50")
        self.assertEqual(pl_amount(1234567.5), "1.234.567,50")
        self.assertEqual(pl_amount("100"), "100,00")
        self.assertEqual(pl_amount(0), "0,00")
        self.assertEqual(pl_amount(None), "")
        self.assertEqual(pl_amount(""), "")

    def test_sheet_amounts_use_pl_format(self):
        from crm.zetom.admin.document_window import standalone_sheet

        paper = self._paper(1, extra_costs=Decimal("1000.00"))
        html = standalone_sheet(paper)
        self.assertIn(">150,00<", html)
        self.assertIn(">1.000,00<", html)
        self.assertIn(">1.150,00<", html)

    def test_facebook_in_footer_and_empty_value_drops_it(self):
        from django.test import override_settings

        from crm.zetom.admin.document_window import standalone_sheet

        paper = self._paper(1)
        self.assertIn("facebook: www.facebook.com/zetomkatowice", standalone_sheet(paper))
        from django.conf import settings

        with override_settings(COMPANY_SIGNATURE={**settings.COMPANY_SIGNATURE, "facebook": ""}):
            paper = self._paper(1)
            self.assertNotIn("facebook:", standalone_sheet(paper))

    def test_accreditation_link_is_underlined(self):
        from crm.zetom.admin.document_window import email_css

        self.assertRegex(email_css(), r"\.of-accred a\s*\{[^}]*text-decoration:\s*underline")
