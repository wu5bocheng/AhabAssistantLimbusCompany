import unittest
from datetime import datetime, timezone
from PIL import Image, ImageDraw
from tasks.mirror.weekly_bonus import read_weekly_lobby, week_key, WeeklyLobby, choose_live_difficulty


def box(x, y):
    return [(x-5, y-5), (x+5,y-5), (x+5,y+5), (x-5,y+5)]


ANCHORS = [("Weekly Bonuses", box(977, 265)), ("Weekly Projeetion Cap", box(1125, 265)),
           ("0/1000", box(1155, 291))]


def screen(cells):
    im = Image.new("L", (1280,720), 35)
    draw = ImageDraw.Draw(im)
    for x, cell in zip((937,975,1012), cells):
        draw.rectangle((x-14,282,x+15,300), fill=54)
        draw.rectangle((x-10,284,x+10,298), fill=cell)
    return im


class TestWeeklyBonus(unittest.TestCase):
    def test_real_sample_brightness_and_hard_f4(self):
        rows = ANCHORS + [("Exploring:", box(940,155)), ("Mirror of Sisyphe -F4", box(1110,155)),
                          ("Miracle in District 20 [HARD]", box(1050,201))]
        self.assertEqual(read_weekly_lobby(screen((207,207,207)), rows), WeeklyLobby(3,True,True))

    def test_all_counts(self):
        for n in range(4):
            with self.subTest(n=n):
                self.assertEqual(read_weekly_lobby(screen((207,)*n+(50,)*(3-n)), ANCHORS),
                                 WeeklyLobby(n,False,None))

    def test_projection_is_not_weekly_bonus(self):
        self.assertIsNone(read_weekly_lobby(screen((50,50,50)),ANCHORS[1:]))

    def test_blank_and_ambiguous(self):
        self.assertIsNone(read_weekly_lobby(Image.new("L",(1280,720),35),ANCHORS))
        self.assertIsNone(read_weekly_lobby(screen((207,123,50)),ANCHORS))

    def test_saved_normal(self):
        rows = ANCHORS + [("Exploring:", box(940,155)), ("Pack [NORMAL]", box(1050,201))]
        self.assertEqual(read_weekly_lobby(screen((207,50,50)),rows), WeeklyLobby(1,True,False))

    def test_static_exploring_label_does_not_keep_previous_hard_mode(self):
        rows = ANCHORS + [("Exploring:", box(940,155))]
        lobby = read_weekly_lobby(screen((50,50,50)),rows)
        self.assertEqual(lobby, WeeklyLobby(0,False,None))
        self.assertIs(choose_live_difficulty(lobby, True), False)

    def test_static_label_can_start_first_weekly_daily_hard(self):
        rows = ANCHORS + [("Exploring:", box(940,155))]
        lobby = read_weekly_lobby(screen((207,207,207)),rows)
        self.assertIs(choose_live_difficulty(lobby, False, weekly_only=True), True)

    def test_floor_or_resume_without_tag_preserves_saved_difficulty(self):
        rows = ANCHORS + [("Exploring:", box(940,155)), ("Mirror of Sisyphe -F4", box(1110,155))]
        lobby = read_weekly_lobby(screen((50,50,50)),rows)
        self.assertEqual(lobby, WeeklyLobby(0,True,None))
        self.assertIs(choose_live_difficulty(lobby, True), True)
        self.assertIs(choose_live_difficulty(lobby, True, after_clear=True), False)
        resume = read_weekly_lobby(screen((50,50,50)),ANCHORS,resume_visible=True)
        self.assertEqual(resume, WeeklyLobby(0,True,None,True))
        self.assertIs(choose_live_difficulty(resume, True), True)
        self.assertIs(choose_live_difficulty(resume, True, after_clear=True), True)

    def test_explicit_saved_difficulty_beats_remaining_bonus(self):
        self.assertIs(choose_live_difficulty(WeeklyLobby(0,True,True), False), True)
        self.assertIs(choose_live_difficulty(WeeklyLobby(3,True,False), True), False)
        self.assertIsNone(choose_live_difficulty(WeeklyLobby(3,True,False), True, weekly_only=True))
        self.assertIsNone(choose_live_difficulty(WeeklyLobby(0,False,None), True, weekly_only=True))

    def test_reset_boundary(self):
        self.assertEqual(week_key(datetime(2026,12,30,20,59,tzinfo=timezone.utc)), "2026-12-24")
        self.assertEqual(week_key(datetime(2026,12,30,21,0,tzinfo=timezone.utc)), "2026-12-31")


if __name__ == "__main__":
    unittest.main()
