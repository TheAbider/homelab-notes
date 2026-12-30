# Windows and PowerShell

PowerShell 7 on a laptop that drives Linux machines over SSH, and a Windows 11 VM.

## Sending things to Linux

### A file piped through PowerShell isn't the same file any more

`Get-Content -Raw f | ssh host 'cat > f'` adds a Windows line end. The checksum is another one, and a script gets a last line of `\r`. Use `scp` and compare checksums, or send base64, with the full path in `$f`:

```powershell
[Convert]::ToBase64String([IO.File]::ReadAllBytes($f)) | ssh host 'base64 -di > f'
```

The `i` makes it ignore the line end. Without it the file is right as well, but `base64` ends with an error.

### Git Bash has its own `ssh`

It doesn't see the keys in Windows' agent. Call `C:\Windows\System32\OpenSSH\ssh.exe` by its full path. In a `ProxyCommand`, that one wants `C:/...`, not `/c/...`.

### `ssh-keygen -N '""'` isn't an empty passphrase in PowerShell 7

It's two quote characters. Write `-N ''`, and test the key: `ssh-keygen -y -P '' -f KEY`.

### Python on Windows writes Windows line ends

Open a shell script you generate with `newline='\n'`.

## PowerShell itself

### Names and comparisons ignore case

`$g` and `$G` are one variable, and so are a parameter `$J` and your own `$j`. `-match`, `-like`, `-contains` and `-eq` ignore case too. When it matters, use `-cmatch`, `-clike`, `-ccontains`, `-ceq`, in the tests as well.

### Lists that aren't what they look like

- `@($null)` has one element. So has `@((Get-Service x*).Name)` when nothing matches.
- `$x = if (...) { @() } else { ... }` sets `$x` to `$null`. Write `$x = @(if (...) { ... })`.
- `@(@('a', 'b'))` is two strings, not a list with one pair. Write `@(,@('a', 'b'))`.

### Arguments that fall apart

- `-net.adapter vmxnet3` is split at the dot. Put the whole argument in quotes: `'-net.adapter=vmxnet3'`.
- In a line you build for `Start-Process -ArgumentList`, a quoted argument that ends in a backslash swallows the next one: `"C:\state\"`. Double the last backslash.
- `(Test-It $a -and $ok)` hands `-and` to the function. Write `((Test-It $a) -and $ok)`.
- `"$vm: text"` doesn't parse. Write `"${vm}: text"`.

### A script piped into `powershell -Command -` runs line by line

A `try`/`finally` over several lines doesn't hold together. Copy the file and run it with `-File`.

### `Stop-Job` on a thread job waits for the program it started

`Start-Job` can be stopped together with its child. Use that one for a time limit.

### `%errorlevel%` in a one-line `cmd /c` is read before the command runs

An install that failed with 1603 was logged as 0. `cmd /v:on /c "... & echo !errorlevel!"`.

### `Invoke-WebRequest` gives you bytes for a checksum file from GitHub

Turned into a string it's a row of numbers. `[Text.Encoding]::UTF8.GetString(...)` first.

## Windows

### OpenSSH's firewall rule counts for private networks only

A fresh install calls its network public, so sshd runs and every connection is refused. A second adapter on a new network starts as public too.

### A process number isn't a process

Windows gives the number of a dead process to the next one. Compare the command line as well.

### `os.chmod` in Python changes only "read-only"

Tests that look at file modes have to run on Linux.

### windows_exporter

- At a first install, give the MSI no feature property at all, not even an empty one, or it installs nothing.
- The update collector is called `update` in the list and `--collector.updates.*` in its options.
- Its own firewall exception admits every address and is off unless you ask for it. Make a rule for your collector's address.

### Look which way your test goes

With the cable out, Windows sent my "over the cable" test through Tailscale, and it passed. `Find-NetRoute -RemoteIPAddress X` names the source address.
