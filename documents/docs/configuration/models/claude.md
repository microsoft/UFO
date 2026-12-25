# Anthropic Claude

## Step 1: Obtain API Key

To use the Claude API, create an account on the [Anthropic Console](https://console.anthropic.com/) and access your API key from the API keys section.

## Step 2: Install Dependencies

Install the required Anthropic Python package:

```bash
pip install -U anthropic==0.37.1
```

## Step 3: Configure Agent Settings

Configure the `HOST_AGENT` and `APP_AGENT` in the `config/ufo/agents.yaml` file to use the Claude API.

If the file doesn't exist, copy it from the template:

```powershell
Copy-Item config\ufo\agents.yaml.template config\ufo\agents.yaml
```

Edit `config/ufo/agents.yaml` with your Claude configuration:

```yaml
HOST_AGENT:
  VISUAL_MODE: True  # Enable visual mode to understand screenshots
  API_TYPE: "claude"  # Use Claude API
  API_BASE: "https://api.anthropic.com"  # Claude API endpoint
  API_KEY: "YOUR_CLAUDE_API_KEY"  # Your Claude API key
  API_MODEL: "claude-sonnet-4-6"  # Claude API model ID
  API_VERSION: "2023-06-01"  # API version

APP_AGENT:
  VISUAL_MODE: True
  API_TYPE: "claude"
  API_BASE: "https://api.anthropic.com"
  API_KEY: "YOUR_CLAUDE_API_KEY"
  API_MODEL: "claude-sonnet-4-6"
  API_VERSION: "2023-06-01"
```

**Configuration Fields:**

- **`VISUAL_MODE`**: Set to `True` to include screenshots. Choose a model that supports image input.
- **`API_TYPE`**: Use `"claude"` for Claude API (case-sensitive in code: lowercase)
- **`API_BASE`**: Claude API endpoint - `https://api.anthropic.com`
- **`API_KEY`**: Your Anthropic API key from the console
- **`API_MODEL`**: Claude API model ID available to your Anthropic account.
- **`API_VERSION`**: API version identifier

**Choosing a model**

The example uses Claude Sonnet 4.6 for both agents. To use a different model, copy its **Claude API ID** from Anthropic's [model overview](https://platform.claude.com/docs/en/models/overview) into each agent's `API_MODEL` field.

If an older configuration stops working, check [model deprecations](https://platform.claude.com/docs/en/about-claude/model-deprecations) for the retirement date and recommended replacement.

**For detailed configuration options, see:**

- [Agent Configuration Guide](../system/agents_config.md) - Complete agent settings reference
- [Model Configuration Overview](overview.md) - Compare different LLM providers
- [Anthropic Documentation](https://docs.anthropic.com/) - Official Claude API docs

## Step 4: Start Using UFO

After configuration, you can start using UFO with the Claude API. Refer to the [Quick Start Guide](../../getting_started/quick_start_ufo2.md) for detailed instructions on running your first tasks.