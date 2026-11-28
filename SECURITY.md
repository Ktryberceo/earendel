# Security

Earendel runs models and programs on your own Mac. A problem that lets a model, a web page or a
file reach outside what the person allowed is a security problem, and we want to hear about it.

## Reporting

Please do not open a public issue for a vulnerability. Use GitHub's private report
(the repository's **Security** tab, «Report a vulnerability»). Say what you did, what happened and
what you expected, with the Earendel version and the macOS version. You will get an answer within
a few days.

## What counts

- A job that reads or writes outside its project folder, or reaches the network, while Arc's
  terminal is on «Protected».
- Anything that sends the person's data to a service they did not turn on.
- A secret (an API key, a password, a cookie) written to a log, a project or a chat.
- A way around the approval of a command, a connector or a download.

## What Earendel does by design

- Cloud models are off until the person turns them on, with a daily budget.
- The models and the libraries projects use are downloaded from pinned sources and checked by
  SHA-256.
- With Arc's terminal on «Open» the person has chosen to remove the protections: Arc can then do
  what their account can.

Security fixes are always released in the open.
