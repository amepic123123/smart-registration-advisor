import io
import json
import sqlite3
import unittest
from pathlib import Path
from unittest.mock import patch

import ai_client
from ai_client import AIUnavailable, CannotClean, clean, find_quote, understand
from models import Wish
from tests.samples import SARA_REPLY

NAME, NUMBER = "سارة أحمد الخطيب", "202110456"
SARA = "بدي أسجل 15 ساعة هالفصل، وما بدي محاضرات الساعة 8، والخميس فاضي إذا بتقدر"


def answer(reply, status="completed", kind="output_text"):
    text = reply if isinstance(reply, str) else json.dumps(reply)
    return {"status": status, "output": [{"type": "reasoning"}, {"type": "message", "content": [
        {"type": kind, "text": text} if kind == "output_text" else {"type": kind, "refusal": "no"}]}]}


class CleanTest(unittest.TestCase):
    def test_identity_is_removed(self):
        for text in ("أنا سارة الخطيب بدي 15 ساعة", "انا ساره بدي 15 ساعة", "لسارة 15 ساعة", "سـارة بدي 15 ساعة", "سَارَة 15 ساعة",
                     "رقمي 202110456 بدي 15 ساعة", "رقمي ٢٠٢١١٠٤٥٦ بدي 15 ساعة", "2021-10-456 15 ساعة", "2 0 2 1 1 0 4 5 6 و 15 ساعة",
                     "20\u200b2110456 15 ساعة", "sara@uni.example 15 ساعة", "0791234567 بدي 15 ساعة",
                     "للخطيب 15 ساعة", "ولسارة 15 ساعة", "سارة_1 15 ساعة", "سارةالخطيب 15 ساعة", "2,0,2,1,1,0,4,5,6 و 15 ساعة",
                     "2021 (10) 456 و 15 ساعة", "202–110–456 و 15 ساعة"):
            with self.subTest(text=text):
                sent = clean(text, NAME, NUMBER)
                self.assertIn("15 ساعه", sent)
                self.assertNotRegex(sent, r"سار|خطيب|\d{3}|@|2 0 2")

    def test_useful_text_survives(self):
        self.assertEqual(clean(SARA, NAME, NUMBER), "بدي اسجل 15 ساعه هالفصل، وما بدي محاضرات الساعه 8، والخميس فاضي اذا بتقدر")
        self.assertIn("1910011100", clean("بدي مادة 1910011100", NAME, NUMBER, ["1910011100"]))
        self.assertEqual(clean("1910011100 15 ساعة", NAME, NUMBER, ["1910011100"]), "1910011100 15 ساعه")
        self.assertEqual(clean("بين 9 10 11", NAME, NUMBER), "بين 9 10 11")
        self.assertNotIn("1910011100", clean("بدي مادة 1910011100", NAME, NUMBER))
        self.assertNotIn(NUMBER, clean(f"مادة {NUMBER}", NAME, NUMBER, [NUMBER]))
        for text in ("I want 15 hours, no class at 8 and Thursday off if possible", "8:00 - 9:30, 11:00 - 12:30", "انا طالب سنه ثانيه",
                     "I'm free on Sunday"):
            self.assertEqual(clean(text, NAME, NUMBER), text.lower())
        self.assertIn("10:30", clean("بعد 10:30 وقبل 14:00", NAME, NUMBER))

    def test_day_letters_are_not_a_spelled_name(self):
        self.assertEqual(clean("بدون دوام خميس ح ث خ", "", ""), "بدون دوام خميس (الاحد الثلاثاء الخميس)")
        for text in ("انا س ح ث خ", "بدي ح ث خ ر", "ر ن ح"):
            with self.subTest(text=text), self.assertRaises(CannotClean):
                clean(text, "", "")

    def test_nothing_is_sent_when_unsure(self):
        for text, name in (("اسمي ليلى بدي 15 ساعة", NAME), ("My name is Lina, 15 hours", NAME),
                           ("بدي الخميس فاضي", "خميس علي"), ("sara wants 15 hours", NAME), ("15 hours, Al-Khateeb", NAME),
                           ("ahmed 15", NAME), ("سارة 15 ساعة", "Sara Khatib"), ("محمد 15 ساعة", "Mohammad Ali"), ("انا لولو بدي 15", NAME),
                           ("I'm Lulu, 15 hours", NAME), ("sara @ uni.example", NAME), ("sara at gmail dot com", NAME),
                           ("+962 79 123 4567 بدي 15", NAME), ("(079) 123,45,67", NAME), ("a" * 1000, NAME), ("079:12:34:56:7", NAME), ("SaraAhmadAlKhatib 15 hours", NAME), ("KhatibSara 15 hours", NAME), ("x at uni.edu.jo", NAME), ("me {at} uni", NAME),
                           ("سااارة 15", NAME), ("سا رة 15", NAME), ("س ا ر ة 15", NAME), ("s a r a", NAME), ("سارا 15", NAME), ("soso 15 hours", NAME),
                           ("079 then 1234 then 567", NAME), ("zero seven nine one two three four", NAME), ("صفر سبعة تسعة واحد اثنين ثلاثة", NAME), ("sarakhatib 15", NAME),
                           ("phone 079 12:34 567", NAME), ("student [at] uni [dot] edu", NAME), ("student (at) uni", NAME), ("ا" * 1001, NAME)):
            with self.subTest(text=text[:20]), self.assertRaises(CannotClean):
                clean(text, name, NUMBER)


class AskTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript((Path(__file__).parent.parent / "schema.sql").read_text())
        self.sent = []
        env = patch.dict("os.environ", OPENAI_API_KEY="test-key")
        env.start()
        self.addCleanup(env.stop)

    def reply(self, body):
        def opened(call, timeout):
            self.sent.append(call)
            if isinstance(body, Exception):
                raise body
            return io.BytesIO(json.dumps(body).encode())
        return patch.object(ai_client.urllib.request, "urlopen", opened)

    def test_sara_and_same_request_same_result(self):
        with self.reply(answer(SARA_REPLY)):
            first = understand(self.db, "أنا سارة، " + SARA, NAME, NUMBER)
            self.assertEqual(understand(self.db, "أنا سارة، " + SARA, NAME, NUMBER), first)
        self.assertEqual((first.hours, first.preferences), (15, (Wish("day_off", "thursday"),)))
        self.assertEqual(len(self.sent), 1)
        body = json.loads(self.sent[0].data)
        self.assertIs(body["store"], False)
        self.assertEqual(set(body), {"model", "store", "reasoning", "instructions", "input", "text"})
        self.assertEqual(set(json.loads(body["input"])), {"message"})
        self.assertNotIn("سار", self.sent[0].data.decode())
        saved = self.db.execute("SELECT sent FROM ai_replies").fetchall()
        self.assertEqual([row[0] for row in saved], [self.sent[0].data.decode()])

    def test_bad_replies_are_refused_and_not_saved(self):
        for body in (answer({**SARA_REPLY, "max_hours": 24}), answer("not json"), answer(SARA_REPLY, status="incomplete"),
                     answer("", kind="refusal"), {}, [], TimeoutError(), OSError(SARA)):
            with self.subTest(body=str(body)[:40]), self.reply(body), self.assertRaises(AIUnavailable) as caught:
                understand(self.db, SARA, NAME, NUMBER)
            self.assertNotIn("بدي", str(caught.exception))
        self.assertEqual(self.db.execute("SELECT count(*) FROM ai_replies").fetchone()[0], 0)

    def test_no_key_sends_nothing(self):
        with patch.dict("os.environ", OPENAI_API_KEY=""), self.reply(answer(SARA_REPLY)), self.assertRaises(AIUnavailable):
            understand(self.db, SARA, NAME, NUMBER)
        self.assertEqual(self.sent, [])

    def test_quotes_must_be_in_the_guide(self):
        articles = {9: "لا يجوز للطالب تسجيل شعبتين تتعارض مواعيد محاضراتهما كلياً أو جزئياً."}
        ask = lambda: find_quote(self.db, "هل يجوز التعارض؟", NAME, NUMBER, articles)
        for reply in ({"found": True, "article": 9, "quote": "يجوز التعارض بإذن العميد."}, {"found": True, "article": 8, "quote": articles[9]},
                      {"found": True, "article": 9, "quote": articles[9].removeprefix("لا ")}, {"found": True, "article": True, "quote": articles[9]},
                      {"found": True, "article": 9, "quote": ""}, {"found": True, "article": None, "quote": None}, {"found": "yes"}):
            with self.subTest(reply=reply), self.reply(answer(reply)), self.assertRaises(AIUnavailable):
                ask()
        with self.reply(answer({"found": False, "article": None, "quote": None})):
            self.assertIsNone(ask())
        articles[10] = "نص آخر"
        with self.reply(answer({"found": True, "article": 9, "quote": articles[9]})):
            self.assertEqual(ask(), (9, articles[9]))


if __name__ == "__main__":
    unittest.main()
