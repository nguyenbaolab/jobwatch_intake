# Limits

What Jobwatch does not do, or does only partly. See also [THREAT_MODEL.md](THREAT_MODEL.md) and [RESULTS.md](RESULTS.md).

- **No real model has been measured.** The demo and the tests use scripted or hand-written replies. API mode has made no real call.
- There is no login. Any program on your computer can call the tools and press the buttons.
- The "embedding" is a stand-in that hashes words, so search does not search by meaning.
- Layouts for CVs, job pages, and email alerts were tested on made-up files only.
- The claim check on a downloaded letter or CV knows a fixed list of skill names, plus numbers. Another skill, or a false sentence made of true words, passes.
- A summary posting from an email digest has no description. No review, letter, or CV is made from it until you paste one.
- Hidden characters are written out in the chat and in saved draft text, not in the posting shown on the review page.
- A status only moves forward: a wrongly confirmed `interview`, `offer`, or `rejected` cannot be undone in the app.
- Two processes writing the same `--data` directory are not protected against each other.

Not done: a real embedding model, labels on real postings, a Redis broker, a lawyer's review of the drafts, deployment, and user accounts.
