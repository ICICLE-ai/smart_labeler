"""HPC clusters reached over SSH: connection profiles, sessions and host keys.

A profile stores the user name, host, port and the PATH of a private key, never the
key itself. An encrypted key is unlocked once per app run with its passphrase; the
decrypted key stays in memory and the passphrase is discarded.
"""
