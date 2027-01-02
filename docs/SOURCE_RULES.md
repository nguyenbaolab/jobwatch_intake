# Source rules for `open` mode (draft)

`open` mode means a Jobwatch that people other than its owner use, where a saved posting may be shown to more than one of them. **It does not exist: there is no such setting, and no code enforces these rules.** They are the conditions for building it. Today every posting is saved by one person for themselves.

## Where a posting may come from

| Source | Private to the person who added it | May be shown to others |
|---|---|---|
| Typed or pasted by that person | Yes | No |
| A page that person saved in their browser (`import-html`) | Yes | No |
| Job alert email to that person's own mailbox (`fetch-mail`) | Yes | No |
| An official API or feed whose terms allow redistribution | Yes | Yes, as those terms say |
| Data under an open licence | Yes | Yes, with the attribution the licence asks |
| The employer's written permission | Yes | Yes, as permitted |

## Never

- Fetching from a site that forbids or blocks automated access.
- Getting around a login, a paywall, a CAPTCHA, a rate limit, or `robots.txt`.
- Treating "it is public" as permission to copy or republish.

## For every shared posting

- Record the source, the original link, the licence or permission, and the date taken. A posting without them stays private.
- Check the terms before adding a source, write down which text was read and when, and check again every 6 months.
- Link to the original. Do not present the copy as Jobwatch's own.
- Remove it when the publisher asks, when the licence ends, and after its deadline.
- Leave out names and contact details of people, or do not share the posting.
- Text in it is untrusted input, as in [THREAT_MODEL.md](THREAT_MODEL.md).

No particular job board or API has been checked against these rules yet.
