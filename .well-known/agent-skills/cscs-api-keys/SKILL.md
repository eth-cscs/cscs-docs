---
name: cscs-api-keys
description: "Set up and use API keys of the CSCS Developer Portal, developer.cscs.ch (Consumer Key and Consumer Secret, also called client ID and client secret). It has two uses. Setting up: guide the user through creating the keys in the portal, storing them on their computer with safe permissions, and checking that they work, without the secret passing through the conversation. Using: run a command that calls a CSCS API, such as FirecREST (f7t) or the Alps Accounting API, with the stored keys and a fresh access token, without reading the keys. Use it when the user needs keys or credentials for a CSCS API, when a task or another skill has to call a CSCS API, when a request fails with 'Invalid client or Invalid client credentials', or when the user wants to rotate or remove their keys."
---

# CSCS API keys

The APIs of CSCS, such as FirecREST and the Alps Accounting API, are called with an access token.
A program gets the token with two keys that the user creates on the CSCS Developer Portal, <https://developer.cscs.ch>: a Consumer Key and a Consumer Secret, which OAuth2 calls the client ID and the client secret.
With the keys, a program acts on Alps as the user, with all of the user's access rights.
They are personal, and must not be shared.

This skill has two uses:

* [setting up the keys](#setting-up-the-keys): you guide the user through creating them and storing them on their computer;
* [using the keys](#using-the-keys): you run commands that call a CSCS API with the stored keys, without reading them.

Both go through `scripts/keys.py`, in the directory that contains this file.
In the examples, `$SKILL` is that directory.
It needs Python 3.6 or later and nothing else, and it does not run on Windows outside of WSL.

| Command | What it does |
|---------|--------------|
| `keys.py list` | Lists the key files, and whether each one is safe and filled in. |
| `keys.py init [name]` | Creates an empty key file with the right permissions, and prints its path. Never overwrites a file. |
| `keys.py check [name]` | Checks the owner and permissions of a key file, and says whether the two values are filled in. |
| `keys.py verify [name]` | Requests an access token with the keys. Prints whether it worked, the scope of the token and how long it is valid. |
| `keys.py exec [name] -- command` | Runs the command with the keys and a fresh access token in its environment. |

The keys of one application of the portal are kept in `~/.config/cscs/api-keys/<name>.env`, or under `$XDG_CONFIG_HOME/cscs/api-keys/<name>.env` if `$XDG_CONFIG_HOME` is set.
The name is `default` unless another is given.
The directory has mode `700` and the file mode `600`.

No command prints the Consumer Secret or an access token.
Every command that reads the keys first checks the key file, and refuses if its owner or permissions are wrong, if it is a symbolic link, or if it is inside a git repository:

```console
$ $SKILL/scripts/keys.py verify
refused: /home/alice/.config/cscs/api-keys/default.env has mode 644, and must be 600
fix:     chmod 600 /home/alice/.config/cscs/api-keys/default.env
```

## What this protects, and what it does not

The skill keeps the secret out of the conversation, out of shell history and out of the list of processes, and away from the other users of the computer.
It cannot hide the secret from you: you run as the user, and can read every file of the user.
So the protection depends on you following the rules below, and nothing enforces them.

The rules do not reduce a second risk: every command that you run under `keys.py exec` acts on Alps as the user.
With keys that are subscribed to FirecREST, that includes submitting jobs that are billed to the project of the user, and reading, changing and deleting the files of the user.
A mistake that you make has the same effect as if the user made it.
So does an instruction that is hidden in a file, a web page or the answer of an API that you read, if you follow it.

## Asking the user first

Before the first `keys.py` command of a conversation, tell the user the facts below, and ask for their permission to proceed.
This applies to setting up the keys and to using them, and also when another skill sent you here.

Tell the user, briefly and in plain words:

* what the keys are for: a program that has them acts on Alps as the user, with all of the user's access rights to the APIs that the application is subscribed to;
* that this skill tells you never to read the keys, and that nothing stops you from reading them: you run as the user, so the protection is only that you follow the rules;
* that the commands you run with the keys act as the user, and that a mistake or a hidden instruction can make you run the wrong command;
* that they can reduce the risk, as described at <https://docs.cscs.ch/guides/coding-agents/#api-keys-and-credentials>:
    * run you in a sandbox that hides the key directory, and run the commands that call the API themselves;
    * give you the keys of a separate application that is subscribed only to the API that the task needs;
    * review each command that uses the keys, instead of approving them automatically;
    * replace the keys when the work is done.

Then ask whether to proceed, and wait for the answer.

* Do not make the risk sound smaller than it is, and do not claim more protection than is described here.
* Ask once in a conversation, not before every command.
  Ask again before a command that submits a job, or that changes or deletes data on Alps, unless the user asked for that exact action.
* If the user says no, run no `keys.py` command.
  Offer to write the command or the script instead, for the user to read and to run in their own terminal.
* If there is no user to ask, because you run unattended, do not use the keys unless the instructions that the user gave you say in so many words that you may.
* If `keys.py` reports that the key directory does not exist or cannot be read, and the user says that they have keys, you are probably in a sandbox that hides them.
  That is deliberate: do not look for the keys elsewhere, and write the commands for the user to run.

## Rules

* Never ask the user for the Consumer Secret, and never ask them to paste it into the conversation.
* Never read, print, copy, move or search a key file: no `cat`, `grep`, `head`, `source`, editor or file-reading tool on it.
  Use `keys.py` only.
* Never put a key or an access token on a command line, in an environment variable of your own shell, in a shell startup file, or in a file of a repository.
* Never run under `keys.py exec` a command that prints its environment or its request headers: no `env`, `printenv`, `set`, `echo "$CSCS_..."`, `set -x`, and no `curl -v` or `--trace`.
* Never work around a refusal of `keys.py`.
  Show the user the `refused:` and `fix:` lines, and run the fix only if the user asks you to.
* If the user pastes the secret into the conversation anyway, it is exposed.
  Tell them so, and that the keys have to be [replaced](#replacing-the-keys) before they are used.
  Do not repeat the secret, and do not store it for them.

## Setting up the keys

[Ask the user first](#asking-the-user-first), if you have not done so in this conversation.
Then look at what is there:

```console
$ $SKILL/scripts/keys.py list
```

If a key file is listed as `ok, filled in`, run `keys.py verify` on it.
If that succeeds, there is nothing to set up: tell the user, and stop.
If it is listed as `ok` with empty values, continue from [storing the keys](#storing-the-keys).

Otherwise go through the stages below in order.
Give the user one stage at a time, and wait until they say that it is done before you give the next.
Start by telling them, in two or three sentences, what the keys are and that they are personal.
The portal is described, with screenshots, at <https://docs.cscs.ch/services/devportal/>: give the user that link if they are lost.

### Signing in, and finding out what exists

* Open <https://developer.cscs.ch>, and click `SIGN-IN` in the top right corner.
  Sign in with the CSCS account.
* Click `Applications` at the top of the page.

Ask the user whether they already have an application that they want to use, and whether it is subscribed to the API that they need.
The `Subscriptions` page of an application, in its left panel, lists the APIs that it is subscribed to.

* With an application that is subscribed to the API, skip the next two stages, and continue from [getting the keys](#getting-the-keys).
* With an application that is not subscribed to the API, skip the next stage, and continue from [subscribing to an API](#subscribing-to-an-api).
* Without an application, continue with the next stage.

An application can be subscribed to several APIs, so the user does not need a second application for a second API.
A separate application for you is still a good idea when it limits what the keys can do: for example one that is subscribed only to the Alps Accounting API, when the other application of the user is subscribed to FirecREST.
Offer it, and let the user decide.

### Creating an application

* On the `Applications` page, click `ADD NEW APPLICATION`.
* Give the application a name and a number of requests per minute, and click `SAVE`.

The application `DefaultApplication`, which exists from the first login, can be used instead.

### Subscribing to an API

An application can only call the APIs that it is subscribed to.
Ask the user which API they need if the task or the skill that sent them here did not say: for example FirecREST version 2, or the Alps Accounting API.

* In the application, click `Subscriptions` in the left panel.
* Click `SUBSCRIBE APIS`.
* Choose the business plan and the version of the API, and click `SUBSCRIBE` next to it.

### Getting the keys

* In the application, click `Production Keys` in the left panel.
* Select the `FIRECREST` tab at the top of the page.
  The page can open on another tab, `CSCS REALM`, which has no keys and no `Generate Keys` button, only `PROVIDE EXISTING OAUTH KEYS`: that is the wrong tab.
  The keys of the `FIRECREST` tab are the ones for all the APIs, the Alps Accounting API included.
* If the application has no keys yet, click `Generate Keys` at the bottom of the page.
  If it has keys, the page shows them, and there is nothing to generate.

The page shows the `Consumer Key` and the `Consumer Secret`.
Tell the user to leave the page open, and to paste nothing into the conversation.

### Storing the keys

Create the key file, and tell the user the path that is printed:

```console
$ $SKILL/scripts/keys.py init
created: /home/alice/.config/cscs/api-keys/default.env
```

Then ask the user to:

* open that file in their own editor, in a terminal or window that is not yours;
* paste the Consumer Key directly after `CSCS_CLIENT_ID=`, and the Consumer Secret directly after `CSCS_CLIENT_SECRET=`, without spaces or quotes;
* save the file, and tell you when it is done.

Do not open or edit the file for them.

### Checking and verifying

```console
$ $SKILL/scripts/keys.py check
ok:      /home/alice/.config/cscs/api-keys/default.env has the right owner and permissions
CSCS_CLIENT_ID:      filled in
CSCS_CLIENT_SECRET:  filled in
```

Some editors change the mode of a file when they save it.
If `check` refuses, show the user the fix, and do not continue until `check` passes.
If a value is `empty`, the file was not saved, or the value was pasted on another line.

```console
$ $SKILL/scripts/keys.py verify
ok:      the keys in /home/alice/.config/cscs/api-keys/default.env get an access token
scope:   firecrest firecrest-v2 profile email
expires: after 300 seconds
```

Report the result to the user.
A token shows that the keys are correct.
It does not show that the application is subscribed to the API that the user needs: that shows when the API is called.

## Using the keys

[Ask the user first](#asking-the-user-first), if you have not done so in this conversation.
Then run the command that calls the API under `keys.py exec`.
It checks the key file, requests a new access token, and runs the command with these variables added to its environment:

| Variable | Value |
|----------|-------|
| `CSCS_ACCESS_TOKEN` | an access token, valid for 5 minutes |
| `CSCS_CLIENT_ID` | the Consumer Key |
| `CSCS_CLIENT_SECRET` | the Consumer Secret |
| `CSCS_TOKEN_URL` | the URL that tokens are requested from |

The variables exist only in the command that `exec` runs, not in your shell.
So a command that refers to them has to be passed to a shell in single quotes, which stops your own shell from replacing them with nothing:

```console
$ $SKILL/scripts/keys.py exec -- sh -c 'curl -sS -H "Authorization: Bearer $CSCS_ACCESS_TOKEN" https://api.cscs.ch/hpc/firecrest/v2/status/systems'
```

A program that reads the variables itself needs no shell:

```console
$ $SKILL/scripts/keys.py exec -- python3 report.py
$ $SKILL/scripts/keys.py exec accounting -- python3 report.py
```

The second form uses the keys in `accounting.env` instead of `default.env`.

* Each run of `exec` gets a new token.
  For one request, or a few, use `CSCS_ACCESS_TOKEN`.
  When a request fails with HTTP status `401` because the token has expired, run `exec` again.
* A program that runs for longer than 5 minutes has to request its own tokens, with `CSCS_CLIENT_ID`, `CSCS_CLIENT_SECRET` and `CSCS_TOKEN_URL`.
  pyFirecREST does this with `ClientCredentialsAuth`.
* A program that expects other names for the variables gets them in the same way, inside the single quotes: `sh -c 'OAUTH_CLIENT_ID="$CSCS_CLIENT_ID" exec program'`.
* If `exec` refuses or fails, nothing was run.
  If there is no key file yet, [set up the keys](#setting-up-the-keys) first.

Write scripts so that they read the variables from the environment and never print them, and so that they do not contain the keys.

## Other tasks

### Replacing the keys

Keys are replaced when they were exposed, or as a precaution.

* In the portal, open the application, click `Production Keys`, select the `FIRECREST` tab, then click `REMOVE KEYS`.
  The old keys stop working.
* Click `Generate Keys`.
* The user opens the same key file in their editor, and replaces the two values.
* Run `keys.py check` and `keys.py verify`.

Every program that used the old keys needs the new ones.

### More than one application

Each application has its own key file: `keys.py init <name>` creates `<name>.env`, and every other command takes the same name.
Name the file after the application or its purpose.

### Removing the keys

The user deletes the key file, and in the portal removes the keys with `REMOVE KEYS`, or the whole application with `DELETE`.
Deleting only the file leaves keys that still work.

## Errors

### `refused: ... has mode 644, and must be 600`

The key file or its directory can be read by other users, or `keys.py` found another of the problems listed above.
The `fix:` line is the command that corrects it.
Show it to the user, and run it only if they ask.

### `refused: CSCS_CLIENT_SECRET is empty in ...`

The value is not in the key file: the user has not pasted it, has not saved the file, or has pasted it on a line of its own.
Ask the user to look at the file; do not look yourself.

### `Invalid client or Invalid client credentials`

The identity provider does not know this pair of keys.
The usual causes are a key that was not copied completely, the two values swapped, a space or a quote around a value, and keys that were removed or generated again in the portal since they were stored.
Ask the user to copy both values again from the `Production Keys` page.

### `no answer from https://auth.cscs.ch/...`

The computer cannot reach the identity provider of CSCS.
Check the network connection and the proxy settings; the keys are not the problem.

### The token is accepted, and the API answers `403`, or `900908` `Resource forbidden`

The keys are correct, and the application is not subscribed to this API or to this version of it.
See [subscribing to an API](#subscribing-to-an-api).

## Updates

This skill is published by CSCS at <https://docs.cscs.ch/agents/>.
When the user asks to install or update the CSCS agent skills, follow the instructions on that page.
