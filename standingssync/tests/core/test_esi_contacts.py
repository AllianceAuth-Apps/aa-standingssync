from http import HTTPStatus
from itertools import product
from types import SimpleNamespace
from typing import NamedTuple
from unittest.mock import patch

import pook

from eveuniverse.tests.testdata.factories_2 import (
    EveEntityAllianceFactory,
    EveEntityCharacterFactory,
    EveEntityCorporationFactory,
    EveEntityFactionFactory,
)

from app_utils.testing import NoSocketsTestCase

from standingssync.core.esi_contacts import (
    EsiContact,
    EsiContactLabel,
    EsiContactsContainer,
)
from standingssync.tests.factories import (
    EsiContactAllianceFactory,
    EsiContactCharacterFactory,
    EsiContactCorporationFactory,
    EsiContactFactionFactory,
    EsiContactFactory,
    EsiContactLabelFactory,
    EveContactFactory,
    make_esi_url,
)
from standingssync.tests.helpers import TestCaseWithClearCache

MODULE_PATH = "standingssync.core.esi_contacts"
WAR_TARGET_LABEL = "WAR TARGETS"


class TestEsiContact(NoSocketsTestCase):
    def test_should_create_new_1(self):
        # when
        obj = EsiContact(1001, EsiContact.Category.CHARACTER, 5.0)
        # then
        self.assertEqual(obj.contact_id, 1001)
        self.assertEqual(obj.contact_type, EsiContact.Category.CHARACTER)
        self.assertEqual(obj.standing, 5.0)

    def test_should_create_new_2(self):
        # when
        obj = EsiContact(1001, "character", 5.0)  # type: ignore
        # then
        self.assertEqual(obj.contact_id, 1001)
        self.assertEqual(obj.contact_type, EsiContact.Category.CHARACTER)
        self.assertEqual(obj.standing, 5.0)

    def test_should_create_new_3(self):
        # when/then
        with self.assertRaises(ValueError):
            EsiContact(1001, "xyz", 5.0)  # type: ignore

    def test_should_convert_is_war_target_to_bool(self):
        # when
        obj = EsiContact(1001, "character", 5.0, is_war_target=1)  # type: ignore
        # then
        self.assertIs(obj.is_war_target, True)

    def test_should_create_all_types(self):
        # given
        params = [
            ("character", EsiContact.Category.CHARACTER),
            ("corporation", EsiContact.Category.CORPORATION),
            ("alliance", EsiContact.Category.ALLIANCE),
            ("faction", EsiContact.Category.FACTION),
        ]
        for value, expected in params:
            with self.subTest(input=value):
                # when
                obj = EsiContact(1001, value, 5.0)
                # then
                self.assertEqual(obj.contact_id, 1001)
                self.assertEqual(obj.contact_type, expected)
                self.assertEqual(obj.standing, 5.0)

    def test_should_clone_contact_1(self):
        # given
        a = EsiContact(1, EsiContact.Category.CHARACTER, 5.0, frozenset([1, 2]))
        # when
        b = a.clone()
        # then
        self.assertEqual(a, b)

    def test_should_clone_contact_2(self):
        # given
        a = EsiContact(1, EsiContact.Category.CHARACTER, 5.0, frozenset([1, 2]))
        # when
        b = a.clone(standing=-10)
        # then
        self.assertEqual(b.contact_id, a.contact_id)
        self.assertEqual(b.contact_type, a.contact_type)
        self.assertEqual(b.label_ids, a.label_ids)
        self.assertEqual(b.standing, -10)

    def test_should_create_from_esi_character(self):
        # given
        esi_dict = {"contact_id": 1, "contact_type": "character", "standing": 5.0}
        # when
        obj = EsiContact.from_esi_dict(esi_dict)
        # then
        self.assertEqual(obj, EsiContact(1, EsiContact.Category.CHARACTER, 5.0))

    def test_should_create_from_esi_corporation(self):
        # given
        esi_dict = {"contact_id": 1, "contact_type": "corporation", "standing": 5.0}
        # when
        obj = EsiContact.from_esi_dict(esi_dict)
        # then
        self.assertEqual(obj, EsiContact(1, EsiContact.Category.CORPORATION, 5.0))

    def test_should_create_from_esi_alliance(self):
        # given
        esi_dict = {"contact_id": 1, "contact_type": "alliance", "standing": 5.0}
        # when
        obj = EsiContact.from_esi_dict(esi_dict)
        # then
        self.assertEqual(obj, EsiContact(1, EsiContact.Category.ALLIANCE, 5.0))

    def test_should_create_from_esi_contact_when_labels_are_none(self):
        # given
        esi_dict = {
            "contact_id": 1,
            "contact_type": "alliance",
            "standing": 5.0,
            "label_ids": None,
        }
        # when
        obj = EsiContact.from_esi_dict(esi_dict)
        # then
        self.assertEqual(obj, EsiContact(1, EsiContact.Category.ALLIANCE, 5.0))

    def test_should_create_from_esi_faction(self):
        # given
        esi_dict = {"contact_id": 1, "contact_type": "faction", "standing": 5.0}
        # when
        obj = EsiContact.from_esi_dict(esi_dict)
        # then
        self.assertEqual(obj, EsiContact(1, EsiContact.Category.FACTION, 5.0))

    def test_should_create_from_eve_entities(self):
        # given
        params = [
            (EveEntityCharacterFactory(), EsiContact.Category.CHARACTER),
            (EveEntityCorporationFactory(), EsiContact.Category.CORPORATION),
            (EveEntityAllianceFactory(), EsiContact.Category.ALLIANCE),
            (EveEntityFactionFactory(), EsiContact.Category.FACTION),
        ]
        for eve_entity, expected in params:
            with self.subTest(category=eve_entity.category):
                # when
                got = EsiContact.from_eve_entity(eve_entity=eve_entity, standing=5.0)
                # then
                self.assertEqual(got, EsiContact(eve_entity.id, expected, 5.0))
                self.assertFalse(got.is_war_target)

    def test_should_create_from_eve_contacts(self):
        cases = [
            (EveEntityAllianceFactory(), EsiContact.Category.ALLIANCE),
            (EveEntityCharacterFactory(), EsiContact.Category.CHARACTER),
            (EveEntityCorporationFactory(), EsiContact.Category.CORPORATION),
            (EveEntityFactionFactory(), EsiContact.Category.FACTION),
        ]
        for eve_entity, category in cases:
            with self.subTest(category=category):
                # given
                eve_contact = EveContactFactory(eve_entity=eve_entity, standing=5.0)
                # when
                got = EsiContact.from_eve_contact(eve_contact)
                # then
                self.assertEqual(got, EsiContact(eve_entity.id, category, 5.0))

    def test_should_create_from_eve_entities_as_war_target(self):
        # when
        got = EsiContact.from_eve_entity(
            eve_entity=EveEntityCharacterFactory(), standing=-10, is_war_target=True
        )
        # then
        self.assertTrue(got.is_war_target)


class TestEsiContactLabel(NoSocketsTestCase):
    def test_should_create_from_esi_dict(self):
        # given
        esi_dict = {"label_id": 42, "label_name": "alpha"}
        # when
        result = EsiContactLabel.from_esi_dict(esi_dict)
        # then
        self.assertEqual(result.id, 42)
        self.assertEqual(result.name, "alpha")

    def test_should_convert_to_dict(self):
        # given
        obj = EsiContactLabel(42, "alpha")
        # when
        result = obj.to_dict()
        # then
        expected = {42: "alpha"}
        self.assertDictEqual(expected, result)

    def test_should_convert_to_esi_dict(self):
        # given
        obj = EsiContactLabel(42, "alpha")
        # when
        result = obj.to_esi_dict()
        # then
        expected = {"label_id": 42, "label_name": "alpha"}
        self.assertDictEqual(expected, result)


@patch(MODULE_PATH + ".STANDINGSSYNC_WAR_TARGETS_LABEL_NAME", WAR_TARGET_LABEL)
class TestEsiContactsContainer(NoSocketsTestCase):
    def test_should_create_empty(self):
        # when
        obj = EsiContactsContainer()
        # then
        self.assertIsInstance(obj, EsiContactsContainer)

    def test_should_create_from_contacts_dict(self):
        # given
        contact_1 = EsiContactFactory()
        contact_2 = EsiContactFactory()
        esi_contacts = [contact_1.to_esi_dict(), contact_2.to_esi_dict()]
        # when
        obj = EsiContactsContainer.from_esi_dicts(esi_contacts)
        # then
        expected = {contact_1, contact_2}
        self.assertSetEqual(obj.contacts(), expected)

    def test_should_create_from_contacts_dict_w_labels(self):
        # given
        label_1 = EsiContactLabelFactory()
        contact_1 = EsiContactFactory(label_ids=[label_1.id])
        label_2 = EsiContactLabelFactory()
        contact_2 = EsiContactFactory(label_ids=[label_1.id, label_2.id])
        esi_contacts = [contact_1.to_esi_dict(), contact_2.to_esi_dict()]
        esi_labels = [label_1.to_esi_dict(), label_2.to_esi_dict()]
        # when
        obj = EsiContactsContainer.from_esi_dicts(esi_contacts, esi_labels)
        # then
        expected = {contact_1, contact_2}
        self.assertSetEqual(obj.contacts(), expected)

    def test_should_create_from_dicts_labels_only(self):
        # given
        label = EsiContactLabelFactory()
        esi_labels = [label.to_esi_dict()]
        # when
        obj = EsiContactsContainer.from_esi_dicts(labels=esi_labels)
        # then
        self.assertEqual(obj.labels(), {label})

    def test_should_create_empty_for_dicts(self):
        # when
        obj = EsiContactsContainer.from_esi_dicts()
        # then
        self.assertIsInstance(obj, EsiContactsContainer)

    def test_should_create_from_esi_contacts(self):
        # given
        contact_1 = EsiContactFactory()
        contact_2 = EsiContactFactory()
        esi_contacts = [contact_1, contact_2]
        # when
        obj = EsiContactsContainer.from_esi_contacts(esi_contacts)
        # then
        expected = {contact_1, contact_2}
        self.assertSetEqual(obj.contacts(), expected)

    def test_should_create_from_esi_contacts_w_labels(self):
        # given
        label_1 = EsiContactLabelFactory()
        contact_1 = EsiContactFactory(label_ids=[label_1.id])
        label_2 = EsiContactLabelFactory()
        contact_2 = EsiContactFactory(label_ids=[label_1.id, label_2.id])
        esi_contacts = [contact_1, contact_2]
        esi_labels = [label_1, label_2]
        # when
        obj = EsiContactsContainer.from_esi_contacts(esi_contacts, esi_labels)
        # then
        expected = {contact_1, contact_2}
        self.assertSetEqual(obj.contacts(), expected)

    def test_should_return_contacts_by_id(self):
        # given
        c1 = EsiContactFactory()
        c2 = EsiContactFactory()
        contacts = EsiContactsContainer.from_esi_contacts([c1, c2])
        # when
        result = contacts.contact_by_id(c1.contact_id)
        # then
        self.assertEqual(result, c1)

    def test_should_raise_error_when_contact_not_found(self):
        # given
        c1 = EsiContactFactory()
        c2 = EsiContactFactory()
        contacts = EsiContactsContainer.from_esi_contacts([c1, c2])
        # when/then
        with self.assertRaises(ValueError):
            contacts.contact_by_id(123456)

    def test_should_raise_error_when_label_not_found(self):
        # given
        contacts = EsiContactsContainer.from_esi_contacts()
        # when/then
        with self.assertRaises(ValueError):
            contacts.label_by_id(123456)

    def test_should_find_label_by_id(self):
        # given
        label = EsiContactLabelFactory()
        contacts = EsiContactsContainer.from_esi_contacts(labels=[label])
        # when
        new_label = contacts.label_by_id(label.id)
        # then
        self.assertEqual(label, new_label)

    def test_should_remove_unknown_label_ids(self):
        # given
        label_1 = EsiContactLabelFactory()
        label_2 = EsiContactLabelFactory()
        contacts = EsiContactsContainer.from_esi_contacts(labels=[label_1])
        contact_1 = EsiContactFactory(label_ids=[label_1.id, label_2.id])
        # when
        contacts.add_contact(contact_1)
        # then
        contact_1a = contacts.contact_by_id(contact_1.contact_id)
        self.assertEqual(contact_1a.label_ids, frozenset([label_1.id]))

    def test_should_return_labels(self):
        # given
        labels = {EsiContactLabelFactory(), EsiContactLabelFactory()}
        obj = EsiContactsContainer.from_esi_contacts(labels=labels)
        # when/then
        self.assertSetEqual(labels, obj.labels())

    def test_should_return_contacts(self):
        # given
        contacts = {EsiContactFactory(), EsiContactFactory()}
        obj = EsiContactsContainer.from_esi_contacts(contacts)
        # when/then
        self.assertSetEqual(contacts, obj.contacts())

    def test_should_remove_contact(self):
        # given
        contact_1 = EsiContactFactory()
        contact_2 = EsiContactFactory()
        esi_contacts = [contact_1.to_esi_dict(), contact_2.to_esi_dict()]
        obj = EsiContactsContainer.from_esi_dicts(esi_contacts)
        # when
        obj.remove_contact(contact_2)
        # then
        expected = {contact_1}
        self.assertSetEqual(obj.contacts(), expected)

    def test_should_remove_several_contacts(self):
        # given
        contact_1 = EsiContactFactory()
        contact_2 = EsiContactFactory()
        contact_3 = EsiContactFactory()
        obj = EsiContactsContainer.from_esi_contacts([contact_1, contact_2, contact_3])
        # when
        obj.remove_contacts([contact_1, contact_2])
        # then
        expected = {contact_3}
        self.assertSetEqual(obj.contacts(), expected)

    def test_should_raise_error_when_trying_to_remove_unknown_contact(self):
        # given
        contact_1 = EsiContactFactory()
        contact_2 = EsiContactFactory()
        obj = EsiContactsContainer.from_esi_contacts([contact_1])
        # when/then
        with self.assertRaises(ValueError):
            obj.remove_contact(contact_2)

    def test_should_convert_to_esi_dict(self):
        # given
        label_1 = EsiContactLabelFactory(id=1)
        contact_1 = EsiContactFactory(contact_id=11, label_ids=[label_1.id])
        label_2 = EsiContactLabelFactory(id=2)
        contact_2 = EsiContactFactory(contact_id=12, label_ids=[label_1.id, label_2.id])
        esi_contacts = [contact_1.to_esi_dict(), contact_2.to_esi_dict()]
        esi_labels = [label_1.to_esi_dict(), label_2.to_esi_dict()]
        obj = EsiContactsContainer.from_esi_dicts(esi_contacts, esi_labels)
        # when/then
        self.assertListEqual(obj.contacts_to_esi_dicts(), esi_contacts)
        self.assertListEqual(obj.labels_to_esi_dicts(), esi_labels)

    def test_should_generate_version_hash(self):
        # given
        label_1 = EsiContactLabelFactory()
        contact_1 = EsiContactFactory(label_ids=[label_1.id])
        label_2 = EsiContactLabelFactory()
        contact_2 = EsiContactFactory(label_ids=[label_1.id, label_2.id])
        esi_contacts = [contact_1.to_esi_dict(), contact_2.to_esi_dict()]
        esi_labels = [label_1.to_esi_dict(), label_2.to_esi_dict()]
        obj_1 = EsiContactsContainer.from_esi_dicts(esi_contacts, esi_labels)
        obj_2 = EsiContactsContainer.from_esi_dicts(esi_contacts, esi_labels)
        # when/then
        self.assertEqual(obj_1.version_hash(), obj_2.version_hash())

    def test_should_find_war_target_id(self):
        # given
        label_1 = EsiContactLabelFactory(name=WAR_TARGET_LABEL)
        label_2 = EsiContactLabelFactory()
        obj = EsiContactsContainer.from_esi_contacts(labels=[label_1, label_2])
        # when
        result = obj.war_target_label_id()
        # then
        self.assertEqual(result, label_1.id)

    def test_should_not_find_war_target_id(self):
        # given
        label_1 = EsiContactLabelFactory(name="alpha")
        label_2 = EsiContactLabelFactory(name="bravo")
        obj = EsiContactsContainer.from_esi_contacts(labels=[label_1, label_2])
        # when
        result = obj.war_target_label_id()
        # then
        self.assertIsNone(result)

    def test_should_return_war_targets(self):
        # given
        wt_label = EsiContactLabelFactory(name=WAR_TARGET_LABEL)
        other_label = EsiContactLabelFactory()
        other_contact = EsiContactFactory(label_ids=[other_label.id])
        war_target = EsiContactFactory(label_ids=[wt_label.id, other_label.id])
        obj = EsiContactsContainer.from_esi_contacts(
            contacts=[other_contact, war_target], labels=[wt_label, other_label]
        )
        # when
        result = obj.war_targets()
        # then
        self.assertSetEqual(result, {war_target})

    def test_should_remove_war_targets(self):
        # given
        wt_label = EsiContactLabelFactory(name=WAR_TARGET_LABEL)
        other_label = EsiContactLabelFactory()
        other_contact = EsiContactFactory(label_ids=[other_label.id])
        war_target = EsiContactFactory(label_ids=[wt_label.id, other_label.id])
        obj = EsiContactsContainer.from_esi_contacts(
            contacts=[other_contact, war_target], labels=[wt_label, other_label]
        )
        # when
        obj.remove_war_targets()
        # then
        self.assertSetEqual(obj.contacts(), {other_contact})

    def test_should_add_eve_contacts(self):
        # given
        obj = EsiContactsContainer()
        contact_1 = EveContactFactory()
        contact_2 = EveContactFactory()
        # when
        obj.add_eve_contacts([contact_1, contact_2])
        # then
        expected = {
            EsiContact.from_eve_contact(contact_1),
            EsiContact.from_eve_contact(contact_2),
        }
        self.assertSetEqual(obj.contacts(), expected)

    def test_should_add_eve_contacts_w_labels(self):
        # given
        label = EsiContactLabelFactory()
        obj = EsiContactsContainer()
        obj.add_label(label)
        label_ids = [label.id]
        contact_1 = EveContactFactory()
        contact_2 = EveContactFactory()
        # when
        obj.add_eve_contacts([contact_1, contact_2], label_ids=label_ids)
        # then
        expected = {
            EsiContact.from_eve_contact(contact_1, label_ids=label_ids),
            EsiContact.from_eve_contact(contact_2, label_ids),
        }
        self.assertSetEqual(obj.contacts(), expected)

    def test_should_create_clone(self):
        # given
        label_1 = EsiContactLabelFactory()
        label_2 = EsiContactLabelFactory()
        contact_1 = EsiContactFactory(label_ids=[label_1.id])
        contact_2 = EsiContactFactory(label_ids=[label_2.id])
        first = EsiContactsContainer.from_esi_contacts(
            contacts=[contact_1, contact_2], labels=[label_1, label_2]
        )
        # when
        second = first.clone()
        # then
        self.assertEqual(first, second)
        second.remove_contact(contact_1)
        self.assertNotIn(contact_1, second.contacts())
        self.assertIn(contact_1, first.contacts())

    def test_should_return_all_contact_ids(self):
        # given
        c1 = EsiContactFactory()
        c2 = EsiContactFactory()
        contacts = EsiContactsContainer.from_esi_contacts([c1, c2])
        # when
        result = contacts.contact_ids()
        # then
        self.assertSetEqual(result, {c1.contact_id, c2.contact_id})


class TestEsiContactsCloneComparisons(NoSocketsTestCase):
    def test_should_return_contacts_difference(self):
        # given
        c1 = EsiContactFactory()
        c2 = EsiContactFactory()
        c3 = EsiContactFactory()
        c4 = EsiContactFactory(standing=5)
        c4a = c4.clone(standing=-10)
        a = EsiContactsContainer.from_esi_contacts([c1, c2, c4])
        b = EsiContactsContainer.from_esi_contacts([c1, c3, c4a])
        # when
        added, removed, changed = a.contacts_difference(b)
        # then
        self.assertSetEqual(added, {c3})
        self.assertSetEqual(removed, {c2})
        self.assertSetEqual(changed, {c4a})


class TestEsiContacts_Prune(TestCaseWithClearCache):
    @pook.on
    def test_should_remove_character_when_alliance_exists_and_has_same_standing(
        self,
    ):
        # given
        corporation_id = 2001
        alliance = EsiContactAllianceFactory(contact_id=3001, standing=-5)
        character_1 = EsiContactCharacterFactory(contact_id=1001, standing=-5)
        character_2 = EsiContactCharacterFactory(contact_id=1002, standing=5)
        pook.post(
            make_esi_url("characters/affiliation"),
            reply=HTTPStatus.OK,
            response_json=[
                {
                    "alliance_id": alliance.contact_id,
                    "character_id": character_1.contact_id,
                    "corporation_id": corporation_id,
                },
                {
                    "character_id": character_2.contact_id,
                    "corporation_id": corporation_id,
                },
            ],
        )
        contacts = EsiContactsContainer.from_esi_contacts(
            [alliance, character_1, character_2]
        )

        # when
        contacts.prune(unmask_war_targets=True, compress_contacts=True)

        # then
        got = contacts.contacts()
        want = {alliance, character_2}
        self.assertSetEqual(got, want)

    @patch(MODULE_PATH + ".esi")
    def test_should_remove_all_redundant_contacts_when_compressing(self, mock_esi):
        # given
        alliance = EsiContactAllianceFactory(standing=5)
        corporation = EsiContactCorporationFactory(standing=5)
        character = EsiContactCharacterFactory(standing=5)
        mock_esi.client.Character.PostCharactersAffiliation.return_value.result.return_value = [
            SimpleNamespace(
                character_id=character.contact_id,
                corporation_id=corporation.contact_id,
                alliance_id=alliance.contact_id,
            )
        ]
        mock_esi.client.Corporation.GetCorporationsCorporationId.return_value.result.return_value = SimpleNamespace(
            alliance_id=alliance.contact_id
        )
        contacts = EsiContactsContainer.from_esi_contacts(
            [alliance, corporation, character]
        )
        # when
        contacts.prune(unmask_war_targets=False, compress_contacts=True)
        # then
        self.assertSetEqual(contacts.contacts(), {alliance})

    @pook.on
    def test_should_remove_neutral_characters_when_their_corporation_and_alliance_are_not_contacts(
        self,
    ):
        # given
        corporation = EsiContactCorporationFactory(contact_id=2001, standing=-5)
        character_1 = EsiContactCharacterFactory(contact_id=1001, standing=0)
        character_2 = EsiContactCharacterFactory(contact_id=1011, standing=0)
        pook.post(
            make_esi_url("characters/affiliation"),
            reply=HTTPStatus.OK,
            response_json=[
                {
                    "character_id": character_1.contact_id,
                    "corporation_id": corporation.contact_id,
                },
                {
                    "character_id": character_2.contact_id,
                    "corporation_id": 2011,
                },
            ],
            persist=True,
        )
        pook.get(
            make_esi_url(f"corporations/{corporation.contact_id}"),
            reply=HTTPStatus.OK,
            response_json={
                "ceo_id": 90000001,
                "creator_id": 90000001,
                "member_count": 42,
                "name": "name",
                "tax_rate": 0,
                "ticker": "ticker",
            },
            persist=True,
        )
        all_contacts = [corporation, character_1, character_2]
        contacts_1 = EsiContactsContainer.from_esi_contacts(all_contacts)
        contacts_2 = EsiContactsContainer.from_esi_contacts(all_contacts)

        # when
        contacts_1.prune(unmask_war_targets=True, compress_contacts=True)
        contacts_2.prune(unmask_war_targets=True, compress_contacts=False)

        # then
        got = contacts_1.contacts()
        want = {corporation, character_1}
        self.assertSetEqual(got, want)
        self.assertSetEqual(contacts_2.contacts(), set(all_contacts))

    @pook.on
    def test_should_remove_neutral_corporations_when_their_alliances_are_not_contacts(
        self,
    ):
        # given
        alliance = EsiContactAllianceFactory(contact_id=3001, standing=-5)
        corporation_1 = EsiContactCorporationFactory(contact_id=2001, standing=0)
        corporation_2 = EsiContactCorporationFactory(contact_id=2002, standing=0)
        pook.get(
            make_esi_url(f"corporations/{corporation_1.contact_id}"),
            reply=HTTPStatus.OK,
            response_json={
                "ceo_id": 90000001,
                "creator_id": 90000001,
                "alliance_id": alliance.contact_id,
                "member_count": 42,
                "name": "name",
                "tax_rate": 0,
                "ticker": "ticker",
            },
            persist=True,
        )
        pook.get(
            make_esi_url(f"corporations/{corporation_2.contact_id}"),
            reply=HTTPStatus.OK,
            response_json={
                "ceo_id": 90000001,
                "creator_id": 90000001,
                "member_count": 42,
                "name": "name",
                "tax_rate": 0,
                "ticker": "ticker",
            },
            persist=True,
        )
        all_contacts = [alliance, corporation_1, corporation_2]
        contacts_1 = EsiContactsContainer.from_esi_contacts(all_contacts)
        contacts_2 = EsiContactsContainer.from_esi_contacts(all_contacts)

        # when
        contacts_1.prune(unmask_war_targets=True, compress_contacts=True)
        contacts_2.prune(unmask_war_targets=True, compress_contacts=False)

        # then
        got = contacts_1.contacts()

        want = {alliance, corporation_1}
        self.assertSetEqual(got, want)
        self.assertSetEqual(contacts_2.contacts(), set(all_contacts))


class ContactState(NamedTuple):
    standing: float
    is_war_target: bool = False


class TestEsiContactsContainer_PruneCombinations(NoSocketsTestCase):
    """Test prune with all combinations of contacts and options."""

    CHARACTER_ID = 1001
    CORPORATION_ID = 2001
    ALLIANCE_ID = 3001

    EXCELLENT = ContactState(10)
    GOOD = ContactState(5)
    NEUTRAL = ContactState(0)
    BAD = ContactState(-5)
    TERRIBLE = ContactState(-10)
    ACTIVE_WAR = ContactState(-10, is_war_target=True)
    PENDING_WAR = ContactState(-5, is_war_target=True)

    CHARACTERS = (EXCELLENT, GOOD, NEUTRAL, BAD, TERRIBLE)
    ORGANIZATIONS = (*CHARACTERS, ACTIVE_WAR, PENDING_WAR)

    # (alliance, corporation, character)
    PARENT_CHILD_CASES = (
        *product((None, *ORGANIZATIONS), ORGANIZATIONS, (None,)),
        *product((None,), (None, *ORGANIZATIONS), CHARACTERS),
        *product((None, *ORGANIZATIONS), (None,), CHARACTERS),
    )
    ALL_CASES = tuple(
        product((None, *ORGANIZATIONS), (None, *ORGANIZATIONS), (None, *CHARACTERS))
    )

    def setUp(self):
        patcher = patch(MODULE_PATH + ".esi")
        client = patcher.start().client
        self.addCleanup(patcher.stop)
        client.Corporation.GetCorporationsCorporationId.return_value.result.return_value = SimpleNamespace(
            alliance_id=self.ALLIANCE_ID
        )
        client.Character.PostCharactersAffiliation.return_value.result.return_value = [
            SimpleNamespace(
                character_id=self.CHARACTER_ID,
                corporation_id=self.CORPORATION_ID,
                alliance_id=self.ALLIANCE_ID,
            )
        ]

    def test_should_keep_all_contacts_without_options(self):
        for alliance, corporation, character in self.PARENT_CHILD_CASES:
            with self.subTest(
                alliance=alliance, corporation=corporation, character=character
            ):
                # given
                contacts = EsiContactsContainer()
                if alliance:
                    contacts.add_contact(
                        EsiContactAllianceFactory(
                            contact_id=self.ALLIANCE_ID,
                            standing=alliance.standing,
                            is_war_target=alliance.is_war_target,
                        )
                    )
                if corporation:
                    contacts.add_contact(
                        EsiContactCorporationFactory(
                            contact_id=self.CORPORATION_ID,
                            standing=corporation.standing,
                            is_war_target=corporation.is_war_target,
                        )
                    )
                if character:
                    contacts.add_contact(
                        EsiContactCharacterFactory(
                            contact_id=self.CHARACTER_ID, standing=character.standing
                        )
                    )
                want = contacts.contacts()
                # when
                contacts.prune(unmask_war_targets=False, compress_contacts=False)
                # then
                self.assertSetEqual(contacts.contacts(), want)

    def test_should_remove_masking_contacts_when_unmasking(self):
        # parent -> children which are removed
        removed = {
            self.ACTIVE_WAR: {
                self.EXCELLENT,
                self.GOOD,
                self.NEUTRAL,
                self.BAD,
                self.TERRIBLE,
                self.ACTIVE_WAR,
                self.PENDING_WAR,
            },
            self.PENDING_WAR: {  # an active war target must not be shown as pending
                self.EXCELLENT,
                self.GOOD,
                self.NEUTRAL,
                self.BAD,
                self.TERRIBLE,
                self.PENDING_WAR,
            },
        }
        for alliance, corporation, character in self.PARENT_CHILD_CASES:
            with self.subTest(
                alliance=alliance, corporation=corporation, character=character
            ):
                # given
                contacts = EsiContactsContainer()
                if alliance:
                    contacts.add_contact(
                        EsiContactAllianceFactory(
                            contact_id=self.ALLIANCE_ID,
                            standing=alliance.standing,
                            is_war_target=alliance.is_war_target,
                        )
                    )
                if corporation:
                    contacts.add_contact(
                        EsiContactCorporationFactory(
                            contact_id=self.CORPORATION_ID,
                            standing=corporation.standing,
                            is_war_target=corporation.is_war_target,
                        )
                    )
                if character:
                    contacts.add_contact(
                        EsiContactCharacterFactory(
                            contact_id=self.CHARACTER_ID, standing=character.standing
                        )
                    )
                removed_ids = set()
                if character:
                    parent = corporation or alliance
                    if character in removed.get(parent, set()):
                        removed_ids.add(self.CHARACTER_ID)
                elif corporation in removed.get(alliance, set()):
                    removed_ids.add(self.CORPORATION_ID)
                want = {
                    obj
                    for obj in contacts.contacts()
                    if obj.contact_id not in removed_ids
                }
                # when
                contacts.prune(unmask_war_targets=True, compress_contacts=False)
                # then
                self.assertSetEqual(contacts.contacts(), want)

    def test_should_remove_redundant_contacts_when_compressing(self):
        # parent -> children which are removed
        removed = {
            None: {self.NEUTRAL},
            self.EXCELLENT: {self.EXCELLENT},
            self.GOOD: {self.GOOD},
            self.NEUTRAL: {self.NEUTRAL},
            self.BAD: {self.BAD},
            self.TERRIBLE: {self.TERRIBLE},
            self.ACTIVE_WAR: {self.TERRIBLE},
            self.PENDING_WAR: {self.BAD},
        }
        for alliance, corporation, character in self.PARENT_CHILD_CASES:
            with self.subTest(
                alliance=alliance, corporation=corporation, character=character
            ):
                # given
                contacts = EsiContactsContainer()
                if alliance:
                    contacts.add_contact(
                        EsiContactAllianceFactory(
                            contact_id=self.ALLIANCE_ID,
                            standing=alliance.standing,
                            is_war_target=alliance.is_war_target,
                        )
                    )
                if corporation:
                    contacts.add_contact(
                        EsiContactCorporationFactory(
                            contact_id=self.CORPORATION_ID,
                            standing=corporation.standing,
                            is_war_target=corporation.is_war_target,
                        )
                    )
                if character:
                    contacts.add_contact(
                        EsiContactCharacterFactory(
                            contact_id=self.CHARACTER_ID, standing=character.standing
                        )
                    )
                removed_ids = set()
                if character:
                    parent = corporation or alliance
                    if character in removed.get(parent, set()):
                        removed_ids.add(self.CHARACTER_ID)
                elif corporation in removed.get(alliance, set()):
                    removed_ids.add(self.CORPORATION_ID)
                if alliance == self.NEUTRAL:
                    removed_ids.add(self.ALLIANCE_ID)
                if corporation == self.NEUTRAL and not alliance:
                    removed_ids.add(self.CORPORATION_ID)
                want = {
                    obj
                    for obj in contacts.contacts()
                    if obj.contact_id not in removed_ids
                }
                # when
                contacts.prune(unmask_war_targets=False, compress_contacts=True)
                # then
                self.assertSetEqual(contacts.contacts(), want)

    def test_should_remove_masking_and_redundant_contacts_with_both_options(self):
        # parent -> children which are removed
        removed = {
            None: {self.NEUTRAL},
            self.EXCELLENT: {self.EXCELLENT},
            self.GOOD: {self.GOOD},
            self.NEUTRAL: {self.NEUTRAL},
            self.BAD: {self.BAD},
            self.TERRIBLE: {self.TERRIBLE},
            self.ACTIVE_WAR: {
                self.EXCELLENT,
                self.GOOD,
                self.NEUTRAL,
                self.BAD,
                self.TERRIBLE,
                self.ACTIVE_WAR,
                self.PENDING_WAR,
            },
            self.PENDING_WAR: {  # an active war target must not be shown as pending
                self.EXCELLENT,
                self.GOOD,
                self.NEUTRAL,
                self.BAD,
                self.TERRIBLE,
                self.PENDING_WAR,
            },
        }
        for alliance, corporation, character in self.PARENT_CHILD_CASES:
            with self.subTest(
                alliance=alliance, corporation=corporation, character=character
            ):
                # given
                contacts = EsiContactsContainer()
                if alliance:
                    contacts.add_contact(
                        EsiContactAllianceFactory(
                            contact_id=self.ALLIANCE_ID,
                            standing=alliance.standing,
                            is_war_target=alliance.is_war_target,
                        )
                    )
                if corporation:
                    contacts.add_contact(
                        EsiContactCorporationFactory(
                            contact_id=self.CORPORATION_ID,
                            standing=corporation.standing,
                            is_war_target=corporation.is_war_target,
                        )
                    )
                if character:
                    contacts.add_contact(
                        EsiContactCharacterFactory(
                            contact_id=self.CHARACTER_ID, standing=character.standing
                        )
                    )
                removed_ids = set()
                if character:
                    parent = corporation or alliance
                    if character in removed.get(parent, set()):
                        removed_ids.add(self.CHARACTER_ID)
                elif corporation in removed.get(alliance, set()):
                    removed_ids.add(self.CORPORATION_ID)
                if alliance == self.NEUTRAL:
                    removed_ids.add(self.ALLIANCE_ID)
                if corporation == self.NEUTRAL and not alliance:
                    removed_ids.add(self.CORPORATION_ID)
                want = {
                    obj
                    for obj in contacts.contacts()
                    if obj.contact_id not in removed_ids
                }
                # when
                contacts.prune(unmask_war_targets=True, compress_contacts=True)
                # then
                self.assertSetEqual(contacts.contacts(), want)

    def test_should_not_change_effective_standing_when_not_unmasking(self):
        for (alliance, corporation, character), compress in product(
            self.ALL_CASES, (False, True)
        ):
            with self.subTest(
                alliance=alliance,
                corporation=corporation,
                character=character,
                compress=compress,
            ):
                # given
                contacts = EsiContactsContainer()
                if alliance:
                    contacts.add_contact(
                        EsiContactAllianceFactory(
                            contact_id=self.ALLIANCE_ID,
                            standing=alliance.standing,
                            is_war_target=alliance.is_war_target,
                        )
                    )
                if corporation:
                    contacts.add_contact(
                        EsiContactCorporationFactory(
                            contact_id=self.CORPORATION_ID,
                            standing=corporation.standing,
                            is_war_target=corporation.is_war_target,
                        )
                    )
                if character:
                    contacts.add_contact(
                        EsiContactCharacterFactory(
                            contact_id=self.CHARACTER_ID, standing=character.standing
                        )
                    )
                want = (character or corporation or alliance or self.NEUTRAL).standing
                # when
                contacts.prune(unmask_war_targets=False, compress_contacts=compress)
                # then
                remaining = {
                    obj.contact_id: obj.standing for obj in contacts.contacts()
                }
                got = remaining.get(
                    self.CHARACTER_ID,
                    remaining.get(
                        self.CORPORATION_ID, remaining.get(self.ALLIANCE_ID, 0)
                    ),
                )
                self.assertEqual(got, want)

    def test_should_have_standing_of_war_target_when_unmasking(self):
        for (alliance, corporation, character), compress in product(
            self.ALL_CASES, (False, True)
        ):
            with self.subTest(
                alliance=alliance,
                corporation=corporation,
                character=character,
                compress=compress,
            ):
                # given
                contacts = EsiContactsContainer()
                if alliance:
                    contacts.add_contact(
                        EsiContactAllianceFactory(
                            contact_id=self.ALLIANCE_ID,
                            standing=alliance.standing,
                            is_war_target=alliance.is_war_target,
                        )
                    )
                if corporation:
                    contacts.add_contact(
                        EsiContactCorporationFactory(
                            contact_id=self.CORPORATION_ID,
                            standing=corporation.standing,
                            is_war_target=corporation.is_war_target,
                        )
                    )
                if character:
                    contacts.add_contact(
                        EsiContactCharacterFactory(
                            contact_id=self.CHARACTER_ID, standing=character.standing
                        )
                    )
                war_targets = {alliance, corporation} & {
                    self.ACTIVE_WAR,
                    self.PENDING_WAR,
                }
                if war_targets:
                    want = min(obj.standing for obj in war_targets)
                else:
                    want = (
                        character or corporation or alliance or self.NEUTRAL
                    ).standing
                # when
                contacts.prune(unmask_war_targets=True, compress_contacts=compress)
                # then
                remaining = {
                    obj.contact_id: obj.standing for obj in contacts.contacts()
                }
                got = remaining.get(
                    self.CHARACTER_ID,
                    remaining.get(
                        self.CORPORATION_ID, remaining.get(self.ALLIANCE_ID, 0)
                    ),
                )
                self.assertEqual(got, want)

    def test_should_remove_factions_when_compressing_only(self):
        for standing, unmask, compress in product(
            (10, 5, 0, -5, -10), (False, True), (False, True)
        ):
            with self.subTest(standing=standing, unmask=unmask, compress=compress):
                # given
                faction = EsiContactFactionFactory(standing=standing)
                contacts = EsiContactsContainer.from_esi_contacts([faction])
                # when
                contacts.prune(
                    unmask_war_targets=unmask,
                    compress_contacts=compress,
                )
                # then
                want = set() if compress else {faction}
                self.assertSetEqual(contacts.contacts(), want)
