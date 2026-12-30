# What I found when I checked everything

My setup had run for years and looked fine. Then I went through all of it, every machine and every script, and wrote down what was wrong. Hardly anything had ever made itself heard. These are the findings that aren't only about my house.

## It looked green

### Half of the alert rules could never fire

They asked for metrics that had never existed, and every rule took "no data" and errors for OK. Now "no data" is an alarm of its own, and a new rule gets forced once.

### A virus scan found nothing because it looked at nothing

183 days in a row it was done in a few milliseconds and said "Infected files: 0". The folder it was meant to scan had become a stale network handle inside the container. A check has to say how much it looked at, and far less than usual is a failure.

### The log store hadn't taken in a line from another machine in 72 days

It was listening. The firewall's log program had died without a word, and the hypervisor's own firewall held its lines back. An alert for every source that goes quiet finds that on the first day.

### Every message of the UPS was switched off

It can send a message for a power failure, a weak battery, a shutdown. None of that was set up.

### Everything that could raise an alarm ran on one VM

If it froze, or the power went, nobody would have said a word. Now [something outside the house](tools/outside-watcher) waits for its check-ins.

### Four out of five messages were about nothing

Restarts after the daily updates, and single DNS answers that got lost. The one that counted stood among them: an update had failed, and a service was down for 15 hours. What helps is to wait for a second or third miss, and to keep quiet during planned restarts.

### A container that crashes every few minutes was never down

Each time it was back before the 15 minutes were over. Count restarts as well.

## It was open

### The Docker socket belonged to everybody

A small service made it world-writable at every boot, and an app with a page on the internet had it mounted. Whoever breaks into that app has root on the machine. Mounting it read-only changes nothing, because that only protects the file and not the API behind it. Take it out, or put a proxy in front that allows a few questions.

### The firewall's list wasn't the truth

From another machine I could reach 24 ports it said nothing about, because Docker opens published ports on its own. Always look from the other machine.

### Apps could write to far more than they needed

They needed a folder or two and had the whole share, photos and documents included. Whoever gets into one of them could have deleted all of it.

### A login token lay in the logs for 30 days

The tunnel had logged the full address of requests it couldn't serve, token included, and the log store had no login. Look for that with a query that counts, not one that prints.

## Updates

### The updater had been abandoned

Its last release was years old, and it only worked because a version number was pinned. Every morning it put whatever was new into 30 containers, with no way back when one of them didn't start. The ones that matter get their updates from a script of mine now. It lets a pinned version get a week old first, looks whether the app works afterwards, and puts the old one back if it doesn't.

### Installed isn't running

One machine had installed three newer kernels in ten weeks and still ran the old one, because nothing ever restarted it. Watch how long a restart has been pending.

## Scripts that delete

I went through 62 scripts and changed 34 of them. The clean-ups were the worst.

- "I can't read this file" counted as "nobody uses this file". With the network share away for a minute, one of them would have deleted everything past its date. Ask first for something that has to be there, and let "can't tell" mean "keep".
- There was no upper limit. Now more than 25 at once stops the run and tells me. The most that one of them had ever needed was 11.
- One deleted the old file and then went looking for a better one. Some never came back. The new one has to be there and checked before the old one goes.
- A record that couldn't be read counted as empty, so everything in it would have been done again.
- One wrote into the file it found, and through a hard link that was another program's file too. Write a new file and put it in the old one's place.
- A second restart in the middle of the first one overwrote the list of what had to come back up. The rest stayed down.

## How I went about it

1. Read a script from top to bottom and write down every suspicion. Change nothing yet.
2. Try to prove each suspicion wrong, in the code and on the running system. Some were.
3. Fix it, and write a test that fails without the fix.
4. Break the fix on purpose. [The test has to notice](notes/testing.md).
5. Put it live with the old copy beside it, and compare checksums.
