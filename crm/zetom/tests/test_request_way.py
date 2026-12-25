# claude
"""The rule "what comes next" for every state of a request."""

from datetime import UTC, datetime, timedelta

from django.test import SimpleTestCase

from crm.status_manager.services.statuses import RequestStatus, Status
from crm.zetom.models import Oferta, Wniosek, Zlecenie
from crm.zetom.services.request_way import (
    Rights,
    State,
    Step,
    chains_of,
    step_of,
    way_of,
)

V = Oferta.Verification
ALL = Rights(choose_main=False, add_offer=True, documents=True, send=True)
START = datetime(2026, 12, 1, tzinfo=UTC)


def _doc(model, pk, status=Status.new, **fields):
    return model(pk=pk, status=status, created_at=START + timedelta(hours=pk), **fields)


def offer(pk=1, status=Status.in_progress, check=V.NONE):
    return _doc(Oferta, pk, status, verification_status=check)


def order(pk=1, status=Status.new, of=1):
    return _doc(Zlecenie, pk, status, from_oferta_id=of)


def application(pk=1, status=Status.new, of=1):
    return _doc(Wniosek, pk, status, from_zlecenie_id=of)


def way(offers=(), orders=(), applications=(), rights=ALL, main=True, status="open"):
    return way_of(status, chains_of(offers, orders, applications), main, rights)


class WayTests(SimpleTestCase):
    def test_every_state_and_its_step(self):
        done = offer(status=Status.done)
        for name, documents, state, step in (
            ("draft", ([offer()],), State.PREPARING, Step.CONTINUE),
            ("returned", ([offer(check=V.REJECTED)],), State.RETURNED, Step.CORRECT),
            ("asked", ([offer(check=V.PENDING)],), State.CHECKING, None),
            ("verified", ([offer(check=V.APPROVED)],), State.READY, Step.SEND),
            (
                "sent",
                ([offer(status=Status.waiting, check=V.APPROVED)],),
                State.CLIENT,
                Step.CREATE_ORDER,
            ),
            ("order", ([done], [order()]), State.ORDER, Step.OPEN_ORDER),
            (
                "order sent",
                ([done], [order(status=Status.waiting)]),
                State.ORDER_SENT,
                Step.CREATE_APPLICATION,
            ),
            (
                "order closed",
                ([done], [order(status=Status.done)]),
                State.ORDER_CLOSED,
                Step.CREATE_APPLICATION,
            ),
            (
                "application",
                ([done], [order(status=Status.done)], [application()]),
                State.APPLICATION,
                Step.OPEN_APPLICATION,
            ),
            (
                "application sent",
                (
                    [done],
                    [order(status=Status.done)],
                    [application(status=Status.waiting)],
                ),
                State.APPLICATION_SENT,
                Step.MARK_DONE,
            ),
        ):
            with self.subTest(name):
                found = way(*documents)
                self.assertEqual((found.chain.state, found.step), (state, step))

    def test_no_documents(self):
        self.assertEqual(way().step, Step.CREATE_OFFER)
        self.assertIsNone(way(rights=Rights()).step)

    def test_an_offer_closed_without_an_order_asks_for_another(self):
        self.assertEqual(way([offer(status=Status.done)]).step, Step.CREATE_OFFER)

    def test_all_done_yet_open_names_what_is_missing(self):
        done = Status.done
        no_offer = way([], [order(5, done, of=None)], [application(9, done, of=5)])
        self.assertEqual(
            (no_offer.missing, no_offer.step), (("offer",), Step.CREATE_OFFER)
        )
        no_order = way([offer(status=done)], [], [application(9, done, of=None)])
        self.assertEqual(
            (no_order.missing, no_order.step), (("order",), Step.ADD_DOCUMENT)
        )

    def test_a_closed_or_cancelled_request_has_no_step(self):
        for status in (
            RequestStatus.closed,
            RequestStatus.cancelled,
            RequestStatus.deleted,
        ):
            with self.subTest(status):
                found = way([offer()], status=status)
                self.assertTrue(found.closed)
                self.assertIsNone(found.step)

    def test_the_main_person_comes_first_for_whoever_chooses_it(self):
        rights = Rights(choose_main=True, add_offer=True, documents=True, send=True)
        ready = [offer(check=V.APPROVED)]
        self.assertEqual(way(ready, main=False, rights=rights).step, Step.CHOOSE_MAIN)
        self.assertEqual(way(ready, main=True, rights=rights).step, Step.SEND)
        self.assertEqual(way(ready, main=False).step, Step.SEND)
        self.assertEqual(way(main=False).step, Step.CREATE_OFFER)

    def test_a_check_is_a_step_only_for_the_asked_person(self):
        pending = [offer(check=V.PENDING)]
        self.assertEqual(
            way(pending, rights=Rights(asked=frozenset({1}))).step, Step.CHECK
        )
        self.assertIsNone(way(pending, rights=Rights(asked=frozenset({2}))).step)

    def test_without_the_right_there_is_no_step(self):
        ready = [offer(check=V.APPROVED)]
        self.assertIsNone(way(ready, rights=Rights(documents=True)).step)
        self.assertIsNone(way(ready, rights=Rights(add_offer=True, send=True)).step)

    def test_the_chain_with_the_most_urgent_step_wins(self):
        found = way([offer(1), offer(2, check=V.APPROVED), offer(3)])
        self.assertEqual((found.chain.offer.pk, found.step), (2, Step.SEND))
        # the step of this person before what the others are at
        found = way(
            [offer(1, check=V.APPROVED), offer(2, check=V.PENDING)],
            rights=Rights(asked=frozenset({2})),
        )
        self.assertEqual((found.chain.offer.pk, found.step), (2, Step.CHECK))


class ChainTests(SimpleTestCase):
    def _shape(self, *documents):
        return [
            tuple(d and d.pk for d in (c.offer, c.order, c.application))
            for c in chains_of(*documents)
        ]

    def test_documents_follow_their_links(self):
        shape = self._shape(
            [offer(1), offer(2)], [order(5, of=1)], [application(9, of=5)]
        )
        self.assertEqual(shape, [(2, None, None), (1, 5, 9)])

    def test_a_document_without_a_link_stands_alone(self):
        shape = self._shape([offer(1)], [order(5, of=None)], [application(9, of=None)])
        self.assertEqual(shape, [(None, None, 9), (None, 5, None), (1, None, None)])

    def test_two_orders_of_one_offer_are_two_chains(self):
        shape = self._shape([offer(1)], [order(5), order(6)], [])
        self.assertEqual(shape, [(1, 6, None), (1, 5, None)])

    def test_two_applications_of_one_order_are_two_chains(self):
        shape = self._shape(
            [offer(1)], [order(5)], [application(8, of=5), application(9, of=5)]
        )
        self.assertEqual(shape, [(1, 5, 9), (1, 5, 8)])

    def test_an_application_ends_the_other_orders_too(self):
        chains = chains_of(
            [],
            [order(5, Status.done, of=None), order(6, Status.done, of=None)],
            [application(9, of=6)],
        )
        states = {c.order.pk: c.state for c in chains}
        self.assertEqual(states, {5: State.FINISHED, 6: State.APPLICATION})
        self.assertIsNone(step_of(next(c for c in chains if c.order.pk == 5), ALL))
