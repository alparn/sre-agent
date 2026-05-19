# Vault

The vault is an Obsidian-compatible Markdown directory used as durable incident
memory.

## What Gets Stored

| Type | Example |
|------|---------|
| Incidents | Investigation summaries and evidence |
| Patterns | Reusable failure signatures |
| Services | Service ownership and dependency notes |
| Runbooks | Safe, repeatable operational procedures |

## Why Markdown

- Easy to review in Git if sanitized
- Works with Obsidian and other editors
- Does not require a hosted knowledge base
- Keeps agent memory transparent and portable

## Security

The local `vault/` directory is ignored by Git by default because incident data
may contain infrastructure names, customer identifiers, or operational details.

Before sharing vault content, remove:

- API keys and tokens
- Customer data
- Internal hostnames
- Private repository names
- Production logs that identify users
