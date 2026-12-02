# Earendel 0.4.0 release candidate qualification

## Mac results on production revision 2177a6859

The tests used the app extracted from the notarized ZIP on the development M2 Max. Both Signal Memory games launched from downloaded archives. A correct sequence won, an incorrect one lost, and R reset each game. Inkling delivered in 644 seconds, including installing Tk for the Homebrew Python. The ChatGPT run delivered in 493 seconds, including about 381 seconds before the job started. It used the already-installed Tk and a prompt with an explicit project path. These runs cannot establish relative model speed.

The first Bevy archive compiled and passed its tests but panicked on launch. After one follow-up, the downloaded revision opened, collected both batteries, displayed victory and reset. The Lua initials script ran directly and printed the expected initials on unseen names. The ZIP also contained a Python wrapper and the job ran a Python check. Existing-file redelivery returned matching bytes without another project write.

## Mac results on production revision 1fc0f3d8f

The notarized ZIP tested on the M2 Max had SHA-256 `1b4effbfd6765c7f006f32f6878cf29905797a9d9e566be9b31452312a590e3b`. GPT delivered the Signal Memory archive in 141.5 seconds after job start. The downloaded game showed victory after the correct sequence, failure after a wrong sequence, and reset after each. The two identical prompts landed in the same conversation. Pressing Stop with the GPT response selected stopped Inkling. The jobs never overlapped, so these timings cannot support a model comparison.

In a separate new project, GPT delivered a single 668-byte Lua script in 36.6 seconds after job start. The downloaded script printed 27 for `-8 3 19 -1`, zero for `5 5`, and 18446744073709551615 for the two signed 64-bit limits. It rejected a fractional input with exit status 1. The host recorded a generic runtime. Switching an existing project from another language to Lua still needs an app test.

## Changes requiring qualification on the replacement ZIP

Check cloud selection throughout admission, queueing, generation and reload. A new empty project should require one Send after selecting GPT. For an existing folder, show which files can be shared before sending. With an independent local project running, check a real outgoing request and actual overlap. Check the reasoning control against the levels advertised by the selected provider. For an explicitly named script language, check both the delivered contents and the finish command.

A source test, an accepted notarization and an interactive test each cover a different property. Record the source revision, exact ZIP digest and extracted app used for each new result. The public release decision follows verification of the replacement artifact.
