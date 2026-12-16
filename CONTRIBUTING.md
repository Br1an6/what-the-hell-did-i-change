# Contributing to what-the-hell-did-i-change (`wthdic`)

Thank you for your interest in contributing to `wthdic`! We welcome contributions from the community to help make terminal diff walkthroughs even better.

## How to Contribute

### Reporting Bugs
- Search existing issues to see if the bug has already been reported.
- If not, create a new issue with a clear title and description.
- Include steps to reproduce the bug and details about your environment (OS, terminal emulator, Python version, TTS backend).

### Suggesting Enhancements
- Check existing issues and discussions to see if the feature has already been proposed.
- Open a new issue describing the enhancement you'd like to see, why it's useful, and how it might be implemented.

### Code Contributions
1. Fork the repository.
2. Create a new branch for your feature or bug fix: `git checkout -b feature/your-feature-name` or `git checkout -b fix/your-bug-name`.
3. Make your changes and add/update tests.
4. Run `pytest` and `ruff check src tests` to verify everything passes cleanly.
5. Commit your changes with a descriptive commit message.
6. Push your branch to your fork and submit a pull request to the main repository.

## Development Setup

1. Clone your fork of the repository:
   ```bash
   git clone https://github.com/your-username/what-the-hell-did-i-change.git
   cd what-the-hell-did-i-change
   ```

2. Create and activate a virtual environment:
   ```bash
   python -m venv .venv
   source .venv/bin/activate  # On Windows: .venv\Scripts\activate
   ```

3. Install in editable mode with dev dependencies:
   ```bash
   pip install -e ".[dev]"
   ```

4. Run the test suite and linter:
   ```bash
   pytest
   ruff check src tests
   ```

## Coding Standards
- Target Python 3.10+ with type annotations.
- Keep `ruff check src tests` clean.
- Add unit tests for schema changes, diagram layout edge cases, TTS cancellation, and TUI interactions.

## Pull Request Process
- Keep your PR focused on a single change.
- Provide a clear description of the changes and link any related issues.
- Be prepared to address feedback during review.

## License
By contributing to `what-the-hell-did-i-change`, you agree that your contributions will be licensed under the project's [GPL-3.0 License](LICENSE).
