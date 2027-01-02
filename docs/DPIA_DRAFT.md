# Data protection impact assessment for CV data (DRAFT, not reviewed by a lawyer)

A working draft laid out after Article 35(7) of the GDPR. It is not a completed assessment, not legal advice, and no claim of compliance.

## Is it needed

Run by one person for their own job search, the processing is likely covered by the household exemption (Article 2(2)(c)). That stops being true when somebody runs Jobwatch for other people. The assessment below is written for that case, before it happens. Whether Article 35(1) then requires a DPIA is a legal question left open: the app evaluates a person against job requirements and handles whole CVs, which argues for doing one.

## (a) What is processed and why

- **People:** the user; people named in a CV (referees); recruiters named in postings and alert emails.
- **Data:** name, location, work and education history, skills, languages; application status and dates; draft letters; chat messages; and anything else the user writes into a CV, which can include special categories (health, union membership, religion). The app does not look for or remove those.
- **Steps:** import a CV, extract requirements from a posting (a model, without the CV), score the fit (code), assemble a letter (code), chat over the saved data (a model), track status.
- **Recipients:** a model server when configured, Anthropic when API mode is on and the user asks (CV sections and the posting), a mail provider, a database the operator configures. See the privacy policy draft.
- **Retention:** nothing is deleted automatically. Proposed periods are in [PRIVACY_POLICY_DRAFT.md](PRIVACY_POLICY_DRAFT.md).

## (b) Necessity and proportionality

| Question | Today |
|---|---|
| Purpose | Help the user choose postings and prepare applications |
| Data minimisation | The posting pipeline never receives the CV. API mode sends CV sections, not the profile's name or location fields, and only when asked. The chat model is not offered the profile without `--share-profile`. Logs hold numbers, not text |
| Legal basis for an operator | Not decided. Contract or consent; consent or another condition under Article 9 if a CV holds special categories |
| Access and portability (15, 20) | Zip export of the stored files |
| Erasure (17) | Delete with confirmation; the limits are listed on the page |
| Rectification (16) | Edit or re-import the profile |
| Solely automated decisions (22) | None about the person by design: the score is advice, and only the person marks an application submitted |
| Transparency | AI notice in the chat, a note on model-written summaries, this draft. No notice to recruiters or referees |

## (c) Risks and (d) measures

Likelihood and severity are judgments of the author, not measurements.

| Risk | Likelihood | Severity | Measures in the code | Left over |
|---|---|---|---|---|
| Another program or user on the computer reads the CV, exports it, or deletes it | Medium on a shared computer | High | Bind to 127.0.0.1, Host and CSRF checks | No login, no encryption. **Not acceptable for a hosted service** |
| CV data goes to an external model | Medium | High | Chat: withheld unless `--share-profile`. API mode: off by default, sent only on a button or command, disclosed beside it, patterns masked | Anything typed in the chat is sent; API mode sends CV section text, names and addresses included |
| A posting manipulates the model into writing or leaking | Medium | Medium | Writes wait for Confirm, no tool sends | The person confirms without reading |
| A false claim about the person reaches an employer | Medium | Medium | Letters are assembled from the CV by code; skill guardrail on drafts | Word matching is narrow |
| A wrong extraction makes the user skip a suitable job | Medium | Medium | Quotes, warnings, the review screen | Accuracy with a real model is not measured |
| One user sees another's data | Low locally | High | One data directory per person, row level security on stored chat | A shared usage ledger is readable by whoever can read the folder |
| Data kept longer than needed | High | Medium | Manual delete | No automatic deletion |
| Deletion leaves copies | Medium | Medium | The result names what stayed | Backups, databases filled by `sql-load`, model servers |

## Conclusion of this draft

For one person on their own computer the remaining risks are theirs to take. **It should not be offered to other people** until there is a login and separation of accounts, encryption, a named operator with a legal basis, automatic retention, a contract with any model provider, a way for recruiters and referees to object, and a lawyer's review of this assessment.
