# Datasets

Checked at the source on 30 December 2026. Nothing has been downloaded yet. Before using a dataset, confirm its licence again and record the version, download date and citation here.

| Dataset | Contents | Licence found | Status |
|---|---|---|---|
| [PERSUADE 2.0](https://github.com/scrosseye/persuade_corpus_2.0) | Over 25,000 essays by US students in grades 6 to 12, collected before November 2022. Human only. | CC BY 4.0, stated in the repository | Usable with attribution |
| [GEDE](https://github.com/lukasgehring/Assessing-LLM-Text-Detection-in-Educational-Contexts) | 916 human essays (402 AAE, 75 PERSUADE, 439 BAWE) and over 12,500 AI-generated or AI-edited ones | **None stated** in the README, and no licence file found | Ask the authors for permission first |
| [ChatGPT-Detector-Bias](https://huggingface.co/datasets/WxWx/ChatGPT-Detector-Bias) | Includes 91 TOEFL essays by non-native writers | MIT on the dataset card. The original essays may have their own terms. | Extra false-positive test only |

## Notes

- GEDE includes text from two other collections, AAE and BAWE, which have their own terms. Check both, even if the GEDE authors agree. Its README says AAE has to be downloaded separately.
- "Publicly available" is not a licence. The brief rules out datasets whose terms are unclear.
- PERSUADE has only 15 writing tasks, by school pupils, so a model trained on it may not suit university work.

## If GEDE permission does not arrive

Use PERSUADE essays as the human samples and generate AI essays from the same 15 tasks. Record the tool, prompt and date for each. Check that the AI tool's terms allow this use. AI samples from one task stay together when the data is split, so use many differently worded prompts.

## Samples still needed

| Set | Human | AI |
|---|---|---|
| Public | at least 500 | at least 500 |
| Local | at least 20, ideally 50 or more | a similar number, on the same topics |

Samples need at least 200 words after headings and references are removed. Shorter ones are left out and counted in the results.
