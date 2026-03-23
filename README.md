# taxfolio-mcp

MCP server for [taxfolio](https://github.com/ajtgjmdjp/taxfolio) — tax-loss harvesting via LLM agents.

## Tools

### `harvest_losses`

Find tax-loss harvesting opportunities. Sells losers, buys same-industry substitutes ranked by correlation.

### `optimize`

Tax-aware portfolio rebalancing via C++20 QP solver.

## Install

```bash
uv pip install taxfolio-mcp
```

## Usage with Claude Desktop

Add to `~/.config/claude/claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "taxfolio": {
      "command": "taxfolio-mcp"
    }
  }
}
```

Then ask Claude: "Find tax-loss harvesting opportunities in my portfolio: INTC 200 shares at $45, NVDA 50 shares at $130"

## License

[AGPL-3.0](LICENSE)
