# AI Act: which class Jobwatch may fall in (DRAFT, not reviewed by a lawyer)

An argument to be checked, not a conformity assessment, not legal advice, and no claim that Jobwatch complies with Regulation (EU) 2024/1689 as amended by Regulation (EU) 2026/1744 (OJ, 24.7.2026). Texts were read from the Publications Office on 2027-01-02.

## What the system does with AI

A language model summarizes a posting, extracts its requirements, and answers in a chat that can propose writes. The fit score, the letter, and the CV suggestions are made by code. In the optional API mode a model also writes the letter's paragraphs from the posting and the CV; code checks their words and numbers against the CV and otherwise copies CV lines. A person decides everything that leaves the computer.

## High risk? The argument that it is not

Annex III, point 4(a), names AI systems "intended to be used for the recruitment or selection of natural persons, in particular to place targeted job advertisements, to analyse and filter job applications, and to evaluate candidates".

- Jobwatch is used by the applicant on postings, not by an employer on applicants. It selects nobody, and no employer receives its score.
- It filters no applications and places no advertisements.
- Its intended purpose is to help one person prepare their own applications.

The other points of Annex III and the product laws of Annex I do not seem to apply.

## Where the argument is weak

- A version that recommends or ranks postings **pushed** to users could be read as targeting job advertisements. This matters for any `open` mode.
- The fit score evaluates the user against a posting. It is for that user's own eyes; if anyone else saw it to choose between people, it would be evaluation of candidates.
- Article 6(3) would not rescue an Annex III system that profiles natural persons: such a system is always high risk. So the argument has to hold at "not in Annex III", not at the exception.
- Offering it to employers, schools, or employment services for choosing or steering people changes the answer. For Annex III systems the high-risk obligations apply from 2 December 2027.

## Duties that may apply anyway

- **Article 50(1)**, applying since 2 August 2026: people interacting with an AI system are to be told so, unless it is obvious. The chat page says so above the first message. Whether that wording and place are enough is not checked. A client that reaches the MCP tools is software, and gets no such notice.
- **Article 50(2)** asks providers of systems that generate text to mark the output in a machine-readable way. Chat replies and summaries are not marked, and whether an exception applies is **not assessed**. This is an open gap.
- A person using Jobwatch for their own search is outside the deployer duties (Article 2(10)). Whoever publishes or runs it under their name may still be a provider; free and open-source release does not lift Article 50 (Article 2(12)). Whether publishing this repository counts as putting a system into service is for a lawyer.

## To settle before offering it to others

The intended purpose in writing, the two Article 50 questions, and who the provider is. The older note on [Article 14](EU_AI_ACT_ARTICLE_14_DRAFT.md) is about human oversight and does not decide the class.
