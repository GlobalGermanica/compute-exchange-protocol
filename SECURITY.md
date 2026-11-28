# Security and deployment boundaries

**CXP v0.1 is a trusted-laboratory prototype, not a production sandbox or public compute service.** Treat a compromised provider or broker as capable of seeing task inputs, falsifying results and abusing its own privileges. Encrypted transport does not protect data from executing parties.

Use only authorized devices, trusted code and non-sensitive inputs, preferably in disposable low-privilege VMs. Explicitly verify certificate pins out of band before entering role credentials. Keep credentials, keys, local state and databases private and outside cloud-synced folders. Restrict listening to loopback or an explicit private address and restrict the firewall to trusted peers. No public listeners, router port forwarding, unrestricted enrollment or unattended operation. An existing private VPN can be used for authorized testing but is not a security sandbox.

The runtime restricts the guest WebAssembly profile and applies subprocess watchdogs; the optional Linux guard adds syscall restrictions and prlimit where available. Host filesystem isolation, comprehensive process cleanup, Windows quotas and full baseline-profile conformance are incomplete. Do not use this release to execute untrusted binaries, even if the module is nominally valid WebAssembly.

The broker's replay protection is designed to prevent multiple logical commits, not duplicate physical execution. The economic extension assumes trusted execution; its credits are experimental task-count units, not currency, proof of useful work or transferable cross-broker balances.

For technical review, reproduce issues locally using synthetic data and share sanitized reproduction steps with the maintainer through a privately agreed channel. Never include role tokens, private keys, live database snapshots or sensitive data in a public issue. A public security contact and vulnerability-disclosure process have not yet been established. See IMPLEMENTATION.md and RELEASE-READINESS.md for detailed open gates.
