from django.template import Context, Template
from django.test import TestCase
from eveuniverse.models import EveEntity
from eveuniverse.tests.testdata.factories_2 import (
    EveEntityAllianceFactory,
    EveEntityCharacterFactory,
    EveEntityCorporationFactory,
)

from standingssync.models import EveWar


class TestTemplateTags(TestCase):
    def test_should_render_alliance_war_participant(self):
        # given
        template = Template("""
            {% load standingssync %}
            {% war_participant obj %}
            """)
        params = [
            (EveEntityAllianceFactory(), "alliance"),
            (EveEntityCorporationFactory(), "corporation"),
            (EveEntityCharacterFactory(), ""),
        ]
        for obj, expected in params:
            with self.subTest(category=obj.category):
                context = Context({"obj": obj})
                # when
                result = template.render(context)
                # then
                self.assertIn(str(obj.id), result)
                self.assertIn(expected, result)

    def test_should_display_no_data_for_empty_obj(self):
        # given
        template = Template("""
            {% load standingssync %}
            {% war_participant obj %}
            """)
        obj = EveEntity.objects.create(id=1)
        context = Context({"obj": obj})
        # when
        result = template.render(context)
        # then
        self.assertIn("[NO DATA]", result)

    def test_should_display_no_data_for_invalid_obj(self):
        # given
        template = Template("""
            {% load standingssync %}
            {% war_participant obj %}
            """)
        context = Context({"obj": "abc"})
        # when
        result = template.render(context)
        # then
        self.assertIn("[NO DATA]", result)

    def test_should_highlight_own_participants_only(self):
        # given
        template = Template("""
            {% load standingssync %}
            {% war_participant obj own_ids=own_ids %}
            """)
        obj = EveEntityAllianceFactory()
        for own_ids, is_highlighted in [({obj.id}, True), ({obj.id + 1}, False)]:
            with self.subTest(is_highlighted=is_highlighted):
                # when
                result = template.render(Context({"obj": obj, "own_ids": own_ids}))
                # then
                self.assertEqual("fw-bold" in result, is_highlighted)
                self.assertEqual(">You</span>" in result, is_highlighted)

    def test_should_render_war_state_icon(self):
        # given
        template = Template("{% load standingssync %}{% war_state_icon state %}")
        icons = {
            EveWar.State.PENDING: "fa-pause",
            EveWar.State.ONGOING: "fa-play",
            EveWar.State.CONCLUDING: "fa-play",
            EveWar.State.RETRACTED: "fa-play",
            EveWar.State.FINISHED: "fa-stop",
        }
        for state, icon in icons.items():
            with self.subTest(state=state):
                # when
                result = template.render(Context({"state": state.value}))
                # then
                self.assertIn(icon, result)
