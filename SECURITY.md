# Security

Blamingo's promise is that a coding agent cannot read or change the sealed tests, and cannot make a failing change pass.
A way around either is a security problem, and we want to hear about it.

## What counts

- A change, test file or prompt that lets the agent read a sealed test or the vault's keys.
- A change that gets a `Passed` verdict or a `success` check while its sealed tests fail.
- A certificate that verifies but does not match the run it claims.
- Anything in the server, the vault repo's workflows or the connector that leaks a token or a secret.

## How to report

Use "Report a vulnerability" on this repo's Security tab if GitHub shows it.
If it does not, open an issue that says only that you have a security report, with no details, and the author will contact you.

Please do not post details in a public issue or pull request.

## What is in scope

The code on `main` of this repo.
The app's server runs on the author's own machine and is not offered to others yet, so please do not test against it.
