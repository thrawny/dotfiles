return {
  {
    "klepp0/nvim-baml-syntax",
    -- lazy.nvim sources the plugin's ftdetect/baml.vim at startup, so *.baml
    -- files get their filetype before the plugin loads.
    ft = "baml",
    dependencies = { "nvim-treesitter/nvim-treesitter" },
    config = function()
      require("baml_syntax").setup()
    end,
  },
}
