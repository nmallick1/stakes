import contextlib
import io
import shutil
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugin" / "skills" / "stakes" / "scripts"))

import blog_check  # noqa: E402

GOOD_POST = """---
title: Write the pull request description first
---

# I write the pull request description before the code

I write the pull request description before I write the code. It sounds backwards, I know. But it's the cheapest design review I've ever found, and it takes ten minutes. If you remember one thing from this post, make it that one.

Here's the idea in one line. If I can't explain the change to a reviewer in plain words, I'm not ready to build it.

![Draft pull request with only a title and three short paragraphs, no code yet](images/draft-pr.png)

## Why it works for me

Writing code feels like progress. Writing a description feels like homework. So I used to skip straight to the editor and figure out the story later, usually at six in the evening.

That's when the trouble showed up. The description would come out vague because the change itself was vague. I'd write "refactor the cache layer" and then struggle to say why.

A reviewer can't review intent they can't see. They end up reviewing syntax instead. That's a waste of a smart person's time.

So I flipped the order. Before I open the editor, I open a draft pull request and write the description. No code. Just words.

## What goes in the draft

I keep it short. Three questions, answered in a sentence or two each.

1. What problem am I solving, in the words of the person who has it?
2. What will I change, and what will I leave alone?
3. How will a reviewer know it works?

The first question is the hard one. I often find I've been solving a problem nobody has. When that happens, I close the draft and go talk to someone. That conversation saves me days.

The second question keeps the scope honest. Writing "I will not touch the retry logic" is a promise. Reviewers hold me to it, and that's the point.

The third question turns into my test plan. If I can't describe how to check the change, I probably don't understand it yet.

```mermaid
flowchart LR
    accTitle: Order of work
    accDescr: Write the description, share it, then write the code and tests, then update the description.
    A[Write the description] --> B[Share the draft]
    B --> C[Write code and tests]
    C --> D[Update the description]
```

## Sharing the draft early

Here's the part people skip. I share the draft before there's any code in it.

That feels exposed at first. You're showing your thinking with nothing to hide behind. But a teammate can read four paragraphs over coffee. They can't read four hundred lines of diff over coffee.

The feedback I get at this stage is different, too. Nobody argues about variable names. They ask whether we need the change at all, or point me at a module that already does half of it. That's the feedback I actually want, and it's free before the code exists.

Later it gets expensive. Once I've written the code, every comment about the approach means throwing work away. I'll defend a bad design just because I've already typed it. Most people will.

## When the code disagrees with the plan

Plans drift. That's fine.

When I find something the draft didn't expect, I update the description first and the code second. It's a small habit, but it keeps the story true. The reviewer reads the final version and sees what changed and why.

Sometimes the update is big. I set out to add a flag and end up deleting a whole class instead. That's a better outcome, but it's a different pull request. The description makes that obvious, so I can split the work instead of hiding a rewrite inside a small fix.

If I notice I'm rewriting the description for the third time, I stop. Something about my understanding is wrong. Better to find that out in prose than in production.

![Pull request timeline showing the description edited twice before the first commit](images/pr-timeline.png)

## What it doesn't fix

This won't make a bad idea good. It just makes it visible sooner.

It also doesn't replace a design document for big changes. If the change crosses teams or needs a migration, I write a proper doc. The draft pull request is for the everyday work, the fixes and small features that make up most of my week.

And it takes discipline. On a busy day I still catch myself opening the editor first. When I do, I try to stop after a few minutes and write the description anyway. Usually it shows me I was about to build the wrong thing.

## How to try it this week

Pick one small change you're about to start. Something you'd normally knock out in an afternoon.

Before you write any code, open a draft pull request. Answer the three questions. Keep each answer short enough to read aloud in one breath.

Then send the link to one person you trust. Not the whole team. Just one. Ask them a single question: does this make sense?

If they say yes, write the code. If they hesitate, you've just saved yourself a rewrite.

## What changed for me

My reviews got shorter. Reviewers stopped asking what the change was for, because the description told them before they asked. The comments I get now are about edge cases and naming, which is where I want them.

My pull requests got smaller, too. A description that runs long is a hint the change is doing too much. I split it before I write it, not after a reviewer asks me to.

I also argue less. When the plan is written down early, disagreements happen while they're cheap. By the time there's code, we've already agreed on the shape of it.

The biggest change is quieter. I think more clearly. Writing the description forces me to decide what I'm doing before my fingers start doing it.

## The habit, not the template

People ask me for a template. I've tried a few, and they always grow until nobody fills them in.

The three questions are enough. What's the problem? What will change? How will we know it works? Anything more and the draft starts to feel like paperwork, and paperwork gets skipped.

Some teams put the questions in a pull request template. That's fine, as long as people answer them before the code and not after. A template filled in at the end is just a summary. The value is in writing it first.

I'd rather you skip the template and keep the habit. Write a few honest sentences before you start. Share them with one person. See what they ask.

## Who reads the description

I used to write descriptions for the reviewer who was about to approve my change. Now I write them for the person who finds this pull request two years from now, while trying to work out why a strange line of code exists.

That person has no context. They weren't in the meeting, and they can't ask me because I've moved to another team. The description is the only explanation they'll ever get, so it had better say what problem we had and why we picked this fix over the obvious alternative.

Writing the description first makes that easier, because the reasons are still fresh. When I write it at the end, I remember what I did. When I write it at the start, I remember why, and the why is the part that ages well.

It also changes how I talk about trade-offs. I'll write down the option I rejected and the reason I rejected it, in a sentence or two. Future readers don't need the whole debate. They need enough to avoid repeating it.

## One small ask

Try it once. Just once, on something small.

If it feels like a waste, you've lost ten minutes. If it catches one bad idea before you build it, you've won back a day. I've made that trade hundreds of times, and I haven't regretted it yet.

Write the description first. Then write the code.
"""


def report(text, *checks, **settings):
    return blog_check.check_text(text, list(checks) or None, **settings)


def check(text, name, **settings):
    return report(text, name, **settings)["checks"][0]


def messages(text, name, **settings):
    return " | ".join(f["message"] for f in check(text, name, **settings)["findings"])


def replace_once(old, new):
    assert GOOD_POST.count(old) == 1, old
    return GOOD_POST.replace(old, new)


class BlogCheckTest(unittest.TestCase):
    def test_good_post_passes_every_check(self):
        result = report(GOOD_POST)
        self.assertTrue(result["passed"], [c for c in result["checks"] if not c["passed"]])
        self.assertEqual([c["name"] for c in result["checks"]], list(blog_check.CHECKS))

    def test_reading_time_fails_when_too_short_or_too_long(self):
        self.assertIn("too short", messages(GOOD_POST, "reading-time", min_minutes=7))
        self.assertIn("too long", messages(GOOD_POST, "reading-time", max_minutes=4))

    def test_reading_time_ignores_code_front_matter_and_image_syntax(self):
        noise = "\n```python\n" + "word " * 500 + "\n```\n\n![" + "alt " * 50 + "](a.png)\n"
        self.assertEqual(report(GOOD_POST + noise)["words"], report(GOOD_POST)["words"])

    def test_code_nested_in_lists_and_quotes_is_not_prose(self):
        nested = "\n1. Run this:\n\n    ```bash\n    echo a \u2014 b foster\n    ```\n\n> ```\n> a \u2014 b\n> ```\n"
        self.assertTrue(check(GOOD_POST + nested, "ai-punctuation")["passed"])
        self.assertTrue(check(GOOD_POST + nested, "ai-phrases")["passed"])

    def test_em_dash_and_decorative_characters_fail_ai_punctuation(self):
        bad = replace_once("It sounds backwards, I know.", "It sounds backwards \u2014 I know \u2192 trust me.")
        found = messages(bad, "ai-punctuation")
        self.assertIn("em dash", found)
        self.assertIn("decorative character U+2192", found)

    def test_arrows_in_menu_paths_are_not_decorative(self):
        menu = replace_once("Plans drift.", "Go to Settings \u2192 General, then Build + configure \u2192 Plugins.")
        self.assertTrue(check(menu, "ai-punctuation")["passed"], messages(menu, "ai-punctuation"))
        base = blog_check.measure(blog_check.parse(GOOD_POST))["counts"]["decorative_symbols"]
        self.assertEqual(blog_check.measure(blog_check.parse(menu))["counts"]["decorative_symbols"], base)
        bullet = GOOD_POST + "\n\n\u2192 Plans drift.\n"
        self.assertIn("decorative character U+2192", messages(bullet, "ai-punctuation"))

    def test_readability_counts_list_items_as_sentences_and_gates_above_50(self):
        paragraph = "# Post\n\n" + " ".join(["We ship small changes every day and the team reviews each one."] * 30)
        items = "# Post\n\n" + "\n".join(["- We ship small changes every day and the team reviews each one"] * 30)
        value = lambda text: blog_check.measure(blog_check.parse(text))["values"]["readability"]
        self.assertAlmostEqual(value(items), value(paragraph), delta=0.5)
        self.assertTrue(check(GOOD_POST, "readability")["passed"])
        self.assertIn("hard to read", messages(
            "# Post\n\n" + " ".join(["Organizational infrastructure modernization necessitates comprehensive "
                                     "operational standardization across heterogeneous environments."] * 30),
            "readability"))
        dense = "# Post\n\n" + " ".join(["Organizational infrastructure modernization necessitates comprehensive "
                                         "operational standardization across heterogeneous environments."] * 30)
        self.assertIn("hard to read", messages(dense, "readability"))
        self.assertIn("needs 300+ prose words", messages("# Short\n\nToo short.", "readability"))

    def test_en_dash_is_allowed_only_in_numeric_ranges(self):
        self.assertTrue(check(replace_once("it takes ten minutes.", "it takes 10\u201315 minutes."),
                              "ai-punctuation")["passed"])
        self.assertIn("en dash outside a numeric range",
                      messages(replace_once("it takes ten minutes.", "it takes ten minutes \u2013 tops."),
                               "ai-punctuation"))

    def test_too_many_emoji_title_case_and_bold_fail_ai_punctuation(self):
        bad = replace_once("## Sharing the draft early", "## Sharing The Draft Early \U0001F680")
        bad = bad.replace("Just words.", "Just words. \U0001F60A\U0001F389")
        bad = bad.replace("Write the description first. Then write the code.",
                          "**Write** the **description** first. Then **write** the **code**.")
        found = messages(bad, "ai-punctuation")
        for expected in ("emoji in a heading", "3 emoji (maximum 2)", "title-case heading", "bold spans"):
            self.assertIn(expected, found)

    def test_ai_phrases_are_reported_with_their_line(self):
        bad = replace_once("Plans drift. That's fine.",
                           "Let's delve into it. In today's fast-paced world, it's not just a plan, it's a promise.")
        line = next(n for n, text in enumerate(bad.splitlines(), 1) if "delve" in text)
        findings = check(bad, "ai-phrases")["findings"]
        self.assertEqual({f["line"] for f in findings}, {line})
        found = " | ".join(f["message"] for f in findings)
        for expected in ("delve", "in today's world", "not just X, but Y"):
            self.assertIn(expected, found)

    def test_repeated_hedges_and_triads_fail_ai_phrases(self):
        filler = "\n\nPerhaps it's possibly fine. Arguably it's potentially useful. "
        filler += "It seems somewhat odd, presumably.\n\n"
        filler += "It's fast, cheap, and simple. It's calm, clear, and kind. It's neat, small, and quick. "
        filler += "It's red, green, or blue."
        found = messages(GOOD_POST + filler, "ai-phrases")
        self.assertIn("hedges", found)
        self.assertIn("three-item lists", found)

    def test_long_paragraph_fails_text_walls(self):
        wall = "\n\n" + " ".join(f"This is sentence number {n} in one long block." for n in range(7))
        self.assertIn("text wall: 7 sentences", messages(GOOD_POST + wall, "text-walls"))

    def test_missing_visuals_and_alt_text_fail_visuals(self):
        start, end = GOOD_POST.index("```mermaid"), GOOD_POST.index("## Sharing the draft early")
        bad = (GOOD_POST[:start] + GOOD_POST[end:]).replace(
            "![Draft pull request with only a title and three short paragraphs, no code yet]", "![]").replace(
            "![Pull request timeline showing the description edited twice before the first commit]"
            "(images/pr-timeline.png)", "")
        found = messages(bad, "visuals")
        self.assertIn("add at least 1", found)
        self.assertIn("image without alt text", found)

    def test_mermaid_diagram_needs_an_accessible_title_or_caption(self):
        bare = GOOD_POST.replace("    accTitle: Order of work\n", "").replace(
            "    accDescr: Write the description, share it, then write the code and tests, then update the "
            "description.\n", "")
        self.assertIn("mermaid diagram without accTitle", messages(bare, "visuals"))
        captioned = bare.replace("```\n\n## Sharing", "```\n\n*How I order the work*\n\n## Sharing")
        self.assertTrue(check(captioned, "visuals")["passed"])

    def test_monotone_and_overlong_sentences_fail_sentence_rhythm(self):
        monotone = "# A post\n\n" + "\n\n".join(["The team shipped the new build to staging on time today."] * 8)
        self.assertIn("monotone rhythm", messages(monotone, "sentence-rhythm"))
        long_sentence = " ".join(["word"] * 40) + "."
        self.assertIn("40-word sentence", messages(replace_once("Plans drift.", long_sentence), "sentence-rhythm"))

    def test_cli_selects_checks_and_sets_exit_codes(self):
        folder = Path(__file__).resolve().parent / "_blog_check_cli"
        folder.mkdir(exist_ok=True)
        self.addCleanup(shutil.rmtree, folder, True)
        good, bad = folder / "good.md", folder / "bad.md"
        good.write_text(GOOD_POST, encoding="utf-8")
        bad.write_text(replace_once("Plans drift.", "Plans drift \u2014 always."), encoding="utf-8")

        def run(*argv):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                try:
                    code = blog_check.main([str(a) for a in argv])
                except SystemExit as exc:
                    code = exc.code
            return code, out.getvalue()

        self.assertEqual(run(good)[0], 0)
        code, output = run(bad, "--check", "reading-time", "--check", "visuals")
        self.assertEqual(code, 0)
        self.assertIn('"visuals"', output)
        self.assertNotIn('"ai-punctuation"', output)
        self.assertEqual(run(bad, "--check", "ai-punctuation")[0], 1)
        self.assertEqual(run(good, "--check", "no-such-check")[0], 2)
        self.assertEqual(run(folder / "missing.md")[0], 2)
        self.assertEqual(run(good, "--min-minutes", "9", "--max-minutes", "8")[0], 2)

    def test_metrics_measure_ai_patterns_and_rhythm_from_counts(self):
        good = blog_check.measure(blog_check.parse(GOOD_POST))
        self.assertEqual(set(good["values"]), set(blog_check.METRICS))
        self.assertTrue(all(v is not None for v in good["values"].values()), good)
        sloppy = GOOD_POST.replace("Plans drift. That's fine.",
                                   "Plans drift, highlighting the intricate interplay of priorities \u2014 a palpable "
                                   "testament to the evolving landscape of collaboration, fostering alignment.")
        worse = blog_check.measure(blog_check.parse(sloppy))
        self.assertGreater(worse["values"]["ai-pattern-density"], good["values"]["ai-pattern-density"])
        for key in ("ai_phrases", "marker_words", "em_dashes"):
            self.assertGreater(worse["counts"][key], good["counts"][key], key)
        monotone = "# A post\n\n" + "\n\n".join(["The team shipped the new build to staging on time today."] * 40)
        self.assertEqual(blog_check.measure(blog_check.parse(monotone))["values"]["sentence-variation"], 0.0)
        self.assertIsNone(blog_check.measure(blog_check.parse("# Short\n\nToo short to measure."))
                          ["values"]["ai-pattern-density"])

    def test_human_likeness_reports_human_and_ai_percent_from_calibrated_signals(self):
        good = blog_check.measure(blog_check.parse(GOOD_POST))
        self.assertEqual(good["values"]["human-likeness"], good["human_likeness"]["human_percent"])
        self.assertGreaterEqual(good["values"]["human-likeness"], 80)
        self.assertEqual(good["human_likeness"]["human_percent"] + good["human_likeness"]["ai_percent"], 100)
        self.assertEqual(set(good["human_likeness"]["signals"]), set(blog_check.HUMAN_SIGNALS))
        tells = (" It's a testament to the intricate interplay of pivotal priorities \u2014 a palpable, "
                 "vibrant tapestry \u2014 that underscores the evolving landscape.")
        sloppy = GOOD_POST.replace("Plans drift. That's fine.", "Plans drift." + tells * 6)
        worse = blog_check.measure(blog_check.parse(sloppy))["human_likeness"]
        self.assertLess(worse["human_percent"], good["human_likeness"]["human_percent"] - 20)
        self.assertEqual(blog_check.interpolate(((3.0, 1.0), (5.0, 0.5), (8.0, 0.0)), 4.0), 0.75)
        self.assertEqual(blog_check.interpolate(((3.0, 1.0), (8.0, 0.0)), 20), 0.0)

    def test_emoji_overuse_and_heavy_em_dashes_lower_human_likeness_but_human_rates_do_not(self):
        def counts_and_density(text):
            measured = blog_check.measure(blog_check.parse(text))
            return measured["counts"], measured["values"]["ai-pattern-density"]
        base_counts, base = counts_and_density(GOOD_POST)
        two = GOOD_POST.replace("Just words.", "Just words. \U0001F60A\U0001F389")
        self.assertEqual(counts_and_density(two)[0]["excess_emoji"], 0)
        heavy = two.replace("Plans drift.", "Plans drift. \U0001F680\U0001F525\U0001F4A1\u2728").replace(
            "## Sharing the draft early", "## Sharing the draft early \U0001F680")
        counts, density = counts_and_density(heavy)
        self.assertEqual(counts["excess_emoji"], 5)  # 6 emoji is 4 beyond the allowance of 2, plus 1 in a heading
        self.assertEqual(counts["decorative_symbols"], base_counts["decorative_symbols"] + 1)  # the sparkle
        self.assertGreater(density, base)
        few = GOOD_POST.replace("Plans drift. That's fine.", "Plans drift \u2014 that's fine \u2014 really.")
        self.assertEqual(counts_and_density(few)[1], base)  # within the human rate of em dashes
        many = GOOD_POST.replace("Plans drift. That's fine.", "Plans drift \u2014 a \u2014 b. " * 4)
        self.assertGreater(counts_and_density(many)[1], base)

    def test_metric_cli_prints_the_value_last_and_fails_when_too_short(self):
        folder = Path(__file__).resolve().parent / "_blog_metric_cli"
        folder.mkdir(exist_ok=True)
        self.addCleanup(shutil.rmtree, folder, True)
        good, short = folder / "good.md", folder / "short.md"
        good.write_text(GOOD_POST, encoding="utf-8")
        short.write_text("# Short\n\nNot enough words.\n", encoding="utf-8")
        for path, expected in ((good, 0), (short, 1)):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = blog_check.main([str(path), "--metric", "readability"])
            self.assertEqual(code, expected)
            last = out.getvalue().strip().splitlines()[-1]
            if expected == 0:
                self.assertEqual(float(last), blog_check.measure(blog_check.parse(GOOD_POST))["values"]["readability"])
            else:
                self.assertIn("too short", last)


if __name__ == "__main__":
    unittest.main()
