# Source Data and Evaluation

## Permitted source material

This project does not require a training dataset. It uses instructor-supplied PDF, DOCX, TXT, or pasted course material. The instructor is responsible for confirming that uploaded material is licensed or permitted for classroom use. Copyrighted textbook chapters must not be uploaded without permission.

## Supported reference dataset

AllenAI SciQ is documented as an optional reference for validation:

- Source: https://huggingface.co/datasets/allenai/sciq
- Description: approximately 13,679 science exam questions
- Typical fields: question, distractor options, correct answer, supporting text
- License: inspect the current Hugging Face dataset card before reuse

The SciQ license and content must be independently verified before any records are downloaded or committed. No real student or CV data is stored by this application.

## Processing

Uploaded text is whitespace-normalized, decrypted PDFs are rejected, unsupported and empty documents are rejected, and source text is split by a bounded Gemini prompt context window. Instructors confirm the source before generation.

## Question validation

Generated questions are automatically checked for:

- Exactly four unique options for multiple-choice questions
- True/False questions restricted to the True and False options
- A correct answer that exactly matches an option
- Duplicate question text
- The requested number of valid questions for each selected type

## Manual evaluation protocol

Test at least five source passages. For each generated quiz, record:

1. Relevance to the source
2. Answer validity
3. Option ambiguity
4. Duplicate questions
5. Explanation correctness
6. Difficulty appropriateness

Use relevant and irrelevant text to test that unsupported facts are not invented. The application is a learning support tool; model output should be reviewed by an instructor.
