# DRAFT - pending human review

This note is a working draft. It is not a conformity assessment, not legal advice, and not a claim that Jobwatch complies with Regulation (EU) 2024/1689.

Source of the quoted legal text: Official Journal of the European Union, OJ L, 2024/1689, 12.7.2024, English edition, Article 14, retrieved from EUR-Lex:

- ELI: http://data.europa.eu/eli/reg/2024/1689/oj
- HTML/PDF entry point: https://eur-lex.europa.eu/eli/reg/2024/1689/oj/eng

The five points below are Article 14(4)(a) to (e). The surrounding paragraphs are quoted only so the five points stay in context.

## Quoted text

Article 14
Human oversight

1. High-risk AI systems shall be designed and developed in such a way, including with appropriate human-machine interface tools, that they can be effectively overseen by natural persons during the period in which they are in use.

2. Human oversight shall aim to prevent or minimise the risks to health, safety or fundamental rights that may emerge when a high-risk AI system is used in accordance with its intended purpose or under conditions of reasonably foreseeable misuse, in particular where such risks persist despite the application of other requirements set out in this Section.

3. The oversight measures shall be commensurate with the risks, level of autonomy and context of use of the high-risk AI system, and shall be ensured through either one or both of the following types of measures:

(a) measures identified and built, when technically feasible, into the high-risk AI system by the provider before it is placed on the market or put into service;

(b) measures identified by the provider before placing the high-risk AI system on the market or putting it into service and that are appropriate to be implemented by the deployer.

4. For the purpose of implementing paragraphs 1, 2 and 3, the high-risk AI system shall be provided to the deployer in such a way that natural persons to whom human oversight is assigned are enabled, as appropriate and proportionate:

(a) to properly understand the relevant capacities and limitations of the high-risk AI system and be able to duly monitor its operation, including in view of detecting and addressing anomalies, dysfunctions and unexpected performance;

(b) to remain aware of the possible tendency of automatically relying or over-relying on the output produced by a high-risk AI system (automation bias), in particular for high-risk AI systems used to provide information or recommendations for decisions to be taken by natural persons;

(c) to correctly interpret the high-risk AI system’s output, taking into account, for example, the interpretation tools and methods available;

(d) to decide, in any particular situation, not to use the high-risk AI system or to otherwise disregard, override or reverse the output of the high-risk AI system;

(e) to intervene in the operation of the high-risk AI system or interrupt the system through a ‘stop’ button or a similar procedure that allows the system to come to a halt in a safe state.

## What the local review screen currently shows

The review screen is a local page bound to 127.0.0.1. It shows the saved posting, the summary, extracted requirements, the fit score and reasons with posting quotes, the draft letter, each claim with its CV section and quote, and CV suggestions with before and after text. The application stays `draft` until a person presses **Mark as submitted**. That button only records a status. The system does not send a letter and does not open an employer page.

## Mapping draft (not a compliance finding)

| Point | Quoted duty | What the screen does today | Gap that a human reviewer still has to judge |
|---|---|---|---|
| 4(a) | understand capacities and limitations, monitor operation, detect anomalies | The screen states the intended action, shows inputs and outputs, and prints the known claim-check limitation. A person can see a missing quote, a low score, or a claim that does not match the CV. | There is no runtime monitor, no accuracy metric on the screen, and no automatic anomaly alarm. |
| 4(b) | remain aware of automation bias | The screen tells the reviewer not to rely on the score or the letter alone, and to read the posting, the CV, and every claim. | A warning is not training, and it does not measure whether the reviewer over-relied on the output. |
| 4(c) | correctly interpret the output, with interpretation tools | Reasons quote the posting when matching text is found. Claims show the CV section id, the quote, and the section text. Requirements are listed as extracted fields. | Interpretation still depends on the reviewer. A claim must restate a CV sentence or list entry, or be a contiguous span of a CV sentence with no negation or limitation. |
| 4(d) | decide not to use the system or disregard, override, or reverse the output | The reviewer can leave the draft unused, press **Stop: do not use this draft**, or simply not press **Mark as submitted**. Status stays `draft`. | There is no later "reverse submitted" control on this screen. Reversal is outside this week-2 page. |
| 4(e) | intervene or interrupt through a stop button or similar procedure that reaches a safe state | **Stop: do not use this draft** records that the person rejected the output. The application remains `draft`. The process does not submit. | The demo pipeline runs to completion before the screen opens. The stop control does not abort an in-flight model call. |

## Status

DRAFT - pending human review.

Do not treat this file as evidence of compliance with the EU AI Act.
