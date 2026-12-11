return {
  "stevearc/conform.nvim",
  opts = function(_, opts)
    opts.formatters = opts.formatters or {}
    opts.formatters_by_ft = opts.formatters_by_ft or {}

    -- Use golangci-lint for Go formatting (respects .golangci.yaml config)
    opts.formatters_by_ft.go = { "golangci-lint" }

    -- Disable formatting for YAML files (Prettier doesn't support custom sequence indentation)
    opts.formatters_by_ft.yaml = {}

    -- The biome extra formats JSON with biome-check but only inside a biome
    -- project; also format JSON files that have no biome.json above them.
    opts.formatters["biome-check"] = {
      require_cwd = false,
    }
  end,
}
