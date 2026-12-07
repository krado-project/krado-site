# krado site

Static project site source preview. The canonical project Forgejo is over Tor; GitHub
mirrors reviewed refs. This checkout contains pages, styles and the offline builder,
not the deployed download directory or any release archives. No repository locations,
keys or launch settings are inferred by the builder.

## Offline draft

On Linux with Python 3.11+, use `python3 -I build.py --draft` in a private copy of the
site source. It builds a fresh `dist/` and refuses to replace existing output. Without
release inputs the download page says no verified downloads are available; it has no
archive or metadata links. The draft withholds network commands while settings are
missing. Neither this command nor passing release inputs authorizes publication.

## Optional reviewed release inputs

Use `--core-release "$CORE_INVENTORY"` and/or `--lite-release "$LITE_INVENTORY"` with the
same command. Each option points to a separate private, reviewer-supplied JSON inventory
outside the site and other source trees. Never commit or publish the inventories, their
paths, private verification records, or staging directories. Do not reuse the old devnet
`downloads/` directory. The builder reads only explicit inputs; it does not fetch files,
look for a latest release, extract archives, or authenticate anything with a signing key.

Before creating either inventory, verify that product's **complete** release with the
trusted project release verifier and the approved policy, independently authenticated
`KEYS`/`MAINTAINERS` and tag/commit, and all required Ed25519 plus SLH-DSA attestations.
For Lite, also review its binding to the separately verified Core dependency. Record
approval for the exact bytes and for the specific files and signer IDs allowed to be public.
The inventory is a trusted packing input, not a verification report or a new trust root.

Use a separate, owner-controlled staging directory for each product. Freeze a private
snapshot before running external verification, and pin the same verified bytes in the
inventory. Keep staging and the site copy private and free of concurrent writers. Next
to the inventory place the original `SHA256SUMS`, `RELEASE.json`, and only the selected
archives. For each attestation, number a directory under `signatures/` from 1 in the
inventory's order; put the original `SHA256SUMS.sig` and `SHA256SUMS.<builder>.slh` there.
Directory numbers are packing slots, not machine IDs or evidence of quorum. Do not edit,
convert line endings, or re-sign any of these files.

Each inventory is a UTF-8 JSON object with exactly these fields (no sample inventory is
shipped):

| Field | Required value |
| --- | --- |
| `schema` | Integer `1`. |
| `product` | `core` or `lite`, matching the option used. |
| `identity` | Object with the approved `tag`, full lowercase hex `commit` and package `version`, all strings exactly as in the verified `RELEASE.json`. |
| `manifest_sha256` | SHA-256 of the exact original `SHA256SUMS` bytes accepted by the external verifier. Compute the pin from that frozen snapshot, not from an unverified replacement. |
| `archives` | Nonempty array of exact archive basenames selected for the site, without duplicates. Every name must have a checksum entry and use the selected product prefix (`krado` or `krado-lite`), its version, and first ten commit characters. Supported suffixes are `source.tar.gz`, Linux `x86_64-generic`, `x86_64-v3` and `aarch64` as `tar.gz`, and Windows `x86_64-generic` and `x86_64-v3` as `zip` (with the platform's `linux-` or `windows-` prefix). |
| `attestations` | Ordered nonempty array of objects, each with exactly `builder` (approved public signer ID), `ed25519_sha256` (hash of the exact `.sig`), and `slh_dsa_sha256` (hash of the exact `.slh`). Supply all records required for that set by the approved release review. |

All inventory digests are 64 lowercase hex characters. The site builder checks that
packing matches the approved byte hashes, the descriptor identity and the selected
archive entries. It does **not** check signatures, trust, quorum, source provenance,
Core/Lite dependency binding, or authorization. The private intermediate output is
made into `dist/` only after all supplied inputs pass the packing checks. The public
files use separate `downloads/core/` and `downloads/lite/` directories; no private
inventory is copied. The complete original checksum file may include files not mirrored
on the site. No replacement checksum file is generated.

## Review before publication

In a separately authorized offline review, inspect a fresh no-input draft for absence
of download files and network placeholders. After external release verification, build
an input-backed draft in another fresh private copy. Compare each output `SHA256SUMS`,
`RELEASE.json` and detached signature byte-for-byte with the approved snapshot. Hash
each output archive and compare its exact basename and digest with its own authenticated
manifest; inspect all links and the output tree for unapproved files or private data.
A build result is not publication approval.

Before enabling the network instructions, supply reviewed RPC/P2P hosts (the page assumes they share
a host; the RPC host may be an onion or clearnet name, but the node's `--peer` takes only
an IP literal, because blocks travel only over clearnet), RPC and P2P ports, RPC TLS pin,
overlay host and port,
genesis time and initial difficulty for the intended network. Review the commands,
network label, and flags against those launch inputs. Do not republish old devnet
settings as a new testnet launch. Canonical Forgejo links and any GitHub mirror links
also require owner-approved URLs and reviewed refs. Keep setup and links absent until
those inputs are approved.
