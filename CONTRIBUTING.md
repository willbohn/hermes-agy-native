# Contributing

Report a reproducible problem or discuss a larger change before coding. Be respectful, critique the change rather than the person, and remove private paths and conversations from reports. For sensitive issues use [private reporting](SECURITY.md).

## Checks

Use Python 3.12 or newer in a virtual environment and Node 24. From the repository root:

```sh
python -m pip install fastapi==0.133.1 starlette==1.10.0 httpx==0.28.1
python -m unittest discover -s tests
npm install --ignore-scripts --no-save --no-package-lock react@19.3.1 react-dom@19.3.1 esbuild@0.28.2 jsdom@29.1.1 @tanstack/react-query@5.108.4
node tests/ui.mjs
```

The backend uses a synthetic ACP peer and the UI uses React with a simulated Desktop SDK. Neither needs a Google account. CI runs these checks and Opengrep. For integration changes, also run `hermes plugins validate . --install-deps` on a clean checkout with Hermes installed. Describe live checks separately.

## AI assistance and review

AI help is welcome. Disclose substantial assistance and what you verified. Understand the changes, respect licenses and never send private reports to third parties. Avoid unattended submissions. CI cannot establish understanding or human review.

Keep pull requests focused. Maintainers check permission handling and data flow before merging relevant changes. For releases, synchronize both manifests and the changelog, test the merged commit and pin the exact commit in a separate Hermes catalog PR.
