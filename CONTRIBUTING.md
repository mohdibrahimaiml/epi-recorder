# Contributing to EPI Recorder

Thank you for your interest in contributing to EPI Recorder! We welcome contributions from the community.

## 🚀 Quick Start

### Development Setup

1. **Fork and Clone**
   ```bash
   git clone https://github.com/mohdibrahimaiml/epi-recorder.git
   cd epi-recorder
   ```

2. **Create Virtual Environment**
   ```bash
   python -m venv venv
   source venv/bin/activate  # On Windows: venv\Scripts\activate
   ```

3. **Install Development Dependencies**
   ```bash
   pip install -e ".[dev]"
   ```

4. **Run Tests**
   ```bash
   pytest
   ```

## 📝 How to Contribute

### Reporting Bugs

If you find a bug, please create an issue with:
- Clear description of the problem
- Steps to reproduce
- Expected vs actual behavior
- EPI version and Python version
- Relevant code snippets or error messages

### Suggesting Features

We love new ideas! Please create an issue with:
- Clear use case description
- Proposed solution or API
- Examples of how it would be used
- Any alternatives you've considered

### Submitting Pull Requests

1. **Create a Branch**
   ```bash
   git checkout -b feature/your-feature-name
   ```

2. **Make Your Changes**
   - Follow our code style (see below)
   - Add tests for new functionality
   - Update documentation as needed

3. **Run Quality Checks**
   ```bash
   # Format code
   black .
   
   # Lint code
   ruff check .
   
   # Run tests
   pytest --cov
   ```

4. **Commit Your Changes**
   ```bash
   git commit -s -m "feat: add amazing feature"
   ```

   The `-s` flag adds the sign-off described under
   [Developer Certificate of Origin](#-developer-certificate-of-origin-dco) below.
   
   We use [Conventional Commits](https://www.conventionalcommits.org/):
   - `feat:` - New feature
   - `fix:` - Bug fix
   - `docs:` - Documentation changes
   - `test:` - Test additions/changes
   - `refactor:` - Code refactoring

5. **Push and Create PR**
   ```bash
   git push origin feature/your-feature-name
   ```
   Then open a PR on GitHub with:
   - Clear title and description
   - Reference to related issues
   - Screenshots/demos if applicable

## 🎨 Code Style

We use automated tools to maintain code quality:

- **Black** for code formatting
- **Ruff** for linting
- **Type hints** for all public APIs
- **Docstrings** for all public functions/classes

### Example:
```python
def verify_signature(
    manifest: ManifestModel,
    public_key_bytes: bytes
) -> tuple[bool, str]:
    """
    Verify manifest signature using Ed25519 public key.
    
    Args:
        manifest: Manifest to verify
        public_key_bytes: Raw Ed25519 public key bytes (32 bytes)
        
    Returns:
        tuple: (is_valid: bool, message: str)
    """
    # Implementation
```

## 🧪 Testing Guidelines

- Write tests for all new features
- If you change something a user sees (a command, its output, an exit code, a
  documented promise), add or update a check in
  [`scripts/user_journey/run.py`](scripts/user_journey/README.md) and run
  `python scripts/user_journey/run.py --source .`
- Maintain >80% code coverage
- Use descriptive test names
- Test edge cases and error conditions

### Example Test:
```python
def test_verify_signature_valid():
    """Verify signature validation works correctly."""
    key = Ed25519PrivateKey.generate()
    manifest = ManifestModel(cli_command="test")
    signed = sign_manifest(manifest, key)
    
    pub_key = key.public_key().public_bytes_raw()
    is_valid, msg = verify_signature(signed, pub_key)
    
    assert is_valid is True
    assert "valid" in msg.lower()
```

## 📚 Documentation

When adding features:
- Update README.md if it affects user-facing functionality
- Add docstrings to new code
- Update relevant documentation files
- Include usage examples

## 🤝 Community Guidelines

- Be respectful and inclusive
- Help others learn and grow
- Give constructive feedback

## 📬 Getting Help

- **Questions**: Use [GitHub Discussions](https://github.com/mohdibrahimaiml/epi-recorder/discussions)
- **Bugs**: Create an [Issue](https://github.com/mohdibrahimaiml/epi-recorder/issues)
- **Email**: mohdibrahim@epilabs.org

## 🎯 Priority Areas

We especially welcome contributions in:
- 🧪 Test coverage improvements
- 📖 Documentation enhancements
- 🐛 Bug fixes
- 🔌 New provider integrations (Anthropic, Cohere, etc.)
- 🌍 Internationalization

## ✍️ Developer Certificate of Origin (DCO)

New contributions must be signed off under version 1.1 of the
[Developer Certificate of Origin](https://developercertificate.org/).
Sign every commit:

```bash
git commit -s -m "feat: add amazing feature"
```

Sign-off means you certify that, under version 1.1 of the DCO:

- (a) the contribution was created in whole or in part by you, and you
  have the right to submit it under the Apache License, Version 2.0; or
- (b) it is based on previous work covered by an appropriate open-source
  license, and you have the right to submit modifications under
  Apache-2.0; or
- (c) it was provided directly to you by another person who certified
  (a), (b), or (c), and you have not modified it; and
- (d) you understand the project and the contribution are public, and a
  record of the contribution (including your sign-off) is maintained
  indefinitely and may be redistributed under Apache-2.0.

Use the name and email you use for your commits. If a commit lacks a
sign-off, a maintainer may ask you to amend it
(`git commit --amend -s`, or rebase with `--signoff`).

This applies to new contributions. It does not rewrite existing commits
or history, transfer your copyright, or grant rights beyond the
Apache-2.0 inbound terms below. If you cannot sign off a contribution —
for example because an employer owns it — say so in the pull request
before submitting it, rather than signing on someone else's behalf.

## 📄 License

By contributing, you agree that your contributions will be licensed under the Apache License, Version 2.0, and you confirm you have the right to license them that way. Do not contribute code you cannot license under those terms (this includes GPLv2-only code, which Apache-2.0 cannot absorb).

---

**Thank you for making EPI Recorder better!** 🚀


 