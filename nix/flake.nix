{
  description = "NixOS + nix-darwin + Home Manager (monorepo) using out-of-store symlinks into this repo";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixpkgs-unstable";
    # Pinned for xwayland 24.1.0 (newer versions crash Steam under xwayland-satellite)
    nixpkgs-xwayland.url = "github:NixOS/nixpkgs/b60793b86201040d9dee019a05089a9150d08b5b";
    nix-darwin.url = "github:nix-darwin/nix-darwin/master";
    nix-darwin.inputs.nixpkgs.follows = "nixpkgs";
    home-manager.url = "github:nix-community/home-manager";
    home-manager.inputs.nixpkgs.follows = "nixpkgs";
    lazy-nvim-nix.url = "github:josh/lazy-nvim-nix";
    lazy-nvim-nix.inputs.nixpkgs.follows = "nixpkgs";
    nvim-auto-save = {
      url = "github:okuuva/auto-save.nvim";
      flake = false;
    };
    nvim-baml-syntax = {
      url = "github:klepp0/nvim-baml-syntax";
      flake = false;
    };
    nvim-codediff = {
      url = "github:thrawny/codediff.nvim";
      flake = false;
    };
    nvim-git-conflict = {
      url = "github:akinsho/git-conflict.nvim";
      flake = false;
    };
    nvim-monokai-pro = {
      url = "github:loctvl842/monokai-pro.nvim";
      flake = false;
    };
    hunk.url = "github:modem-dev/hunk";
    herdr = {
      url = "github:herdrdev/herdr-nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    herdr-core-skills = {
      url = "git+https://github.com/herdrdev/herdr-core?ref=master&shallow=1";
      flake = false;
    };
    nix-index-database.url = "github:Mic92/nix-index-database";
    nix-index-database.inputs.nixpkgs.follows = "nixpkgs";
    nixos-hardware.url = "github:NixOS/nixos-hardware";
    nur.url = "github:nix-community/NUR";
    helium-browser.url = "github:schembriaiden/helium-browser-nix-flake";
    helium-browser.inputs.nixpkgs.follows = "nixpkgs";
    linux-systems.url = "github:nix-systems/default-linux";
    xremap-flake.url = "github:xremap/nix-flake";
    disko.url = "github:nix-community/disko";
    disko.inputs.nixpkgs.follows = "nixpkgs";
    srvos.url = "github:nix-community/srvos";
    srvos.inputs.nixpkgs.follows = "nixpkgs";
    llm-agents.url = "github:numtide/llm-agents.nix";
    nix-openclaw.url = "github:openclaw/nix-openclaw";
    thrawny-pkgs = {
      url = "github:thrawny/nix-pkgs";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    zmx.url = "github:thrawny/zmx-flake";
    # Superlogical's Rex. Only the preview channel publishes releases so far;
    # the lock pins the exact release the channel URL names.
    rex = {
      url = "https://pkgs.superlogical.com/rex/nix/preview.tar.gz";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    quotabar = {
      url = "github:thrawny/quotabar";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    # Hex dictation. Following our nixpkgs keeps its glibc in step with the
    # system's graphics drivers, which its Vulkan window needs.
    hex = {
      url = "github:anomalyco/hex";
      inputs.nixpkgs.follows = "nixpkgs";
      inputs.home-manager.follows = "home-manager";
    };
    agent-browser = {
      url = "github:vercel-labs/agent-browser";
      flake = false;
    };
    cursor-plugins = {
      url = "github:cursor/plugins";
      flake = false;
    };
    mattpocock-skills = {
      url = "github:mattpocock/skills";
      flake = false;
    };
    janestreet-skills = {
      url = "github:janestreet/agent_skills";
      flake = false;
    };
    anthropic-skills = {
      url = "github:anthropics/skills";
      flake = false;
    };
  };

  outputs =
    {
      self,
      nixpkgs,
      home-manager,
      nix-darwin,
      lazy-nvim-nix,
      nvim-auto-save,
      nvim-baml-syntax,
      nvim-codediff,
      nvim-git-conflict,
      nvim-monokai-pro,
      hunk,
      herdr,
      herdr-core-skills,
      nix-index-database,
      nixos-hardware,
      nur,
      helium-browser,
      xremap-flake,
      nixpkgs-xwayland,
      disko,
      srvos,
      llm-agents,
      nix-openclaw,
      thrawny-pkgs,
      zmx,
      rex,
      quotabar,
      hex,
      agent-browser,
      cursor-plugins,
      mattpocock-skills,
      janestreet-skills,
      anthropic-skills,
      ...
    }:
    let
      inherit (nixpkgs) lib;
      storeHomeAssets = {
        config = builtins.path {
          path = ../config;
          name = "dotfiles-config";
        };
        skills = builtins.path {
          path = ../skills;
          name = "dotfiles-skills";
        };
        bin = builtins.path {
          path = ../bin;
          name = "dotfiles-bin";
        };
      };
      agentAssets = import ./lib/agent-skills.nix {
        inherit
          agent-browser
          anthropic-skills
          cursor-plugins
          herdr
          herdr-core-skills
          janestreet-skills
          lib
          mattpocock-skills
          ;
        containerAssets = storeHomeAssets;
      };
      direnvAssets = import ./lib/direnv-assets.nix;
      flakeArgs = {
        inherit
          nix-openclaw
          quotabar
          hex
          agentAssets
          direnvAssets
          herdr
          hunk
          lazy-nvim-nix
          llm-agents
          nix-index-database
          nvim-auto-save
          nvim-baml-syntax
          nvim-codediff
          nvim-git-conflict
          nvim-monokai-pro
          thrawny-pkgs
          zmx
          rex
          ;
        containerAssets = storeHomeAssets;
      };

      mkHost =
        {
          system,
          modules,
        }:
        let
          nurPkgs = import nur {
            nurpkgs = nixpkgs.legacyPackages.${system};
            pkgs = nixpkgs.legacyPackages.${system};
          };
        in
        lib.nixosSystem {
          inherit system;
          specialArgs = {
            inherit
              self
              llm-agents
              nix-openclaw
              agentAssets
              direnvAssets
              thrawny-pkgs
              nurPkgs
              xremap-flake
              nixpkgs-xwayland
              helium-browser
              ;
          };
          modules = [
            srvos.nixosModules.desktop
            srvos.nixosModules.mixins-trusted-nix-caches
            home-manager.nixosModules.home-manager
            zmx.nixosModules.cache
            {
              home-manager.extraSpecialArgs = flakeArgs;
            }
          ]
          ++ modules;
        };

      # Headless hosts (servers) - no desktop/Wayland modules
      mkHeadlessHost =
        {
          system,
          modules,
        }:
        let
          nurPkgs = import nur {
            nurpkgs = nixpkgs.legacyPackages.${system};
            pkgs = nixpkgs.legacyPackages.${system};
          };
        in
        lib.nixosSystem {
          inherit system;
          specialArgs = {
            # system.nix requires these even if headless HM doesn't use them
            inherit
              self
              llm-agents
              nix-openclaw
              agentAssets
              direnvAssets
              thrawny-pkgs
              nurPkgs
              xremap-flake
              zmx
              ;
          };
          modules = [
            srvos.nixosModules.server
            srvos.nixosModules.mixins-trusted-nix-caches
            home-manager.nixosModules.home-manager
            disko.nixosModules.disko
            zmx.nixosModules.cache
            {
              home-manager.extraSpecialArgs = flakeArgs;
            }

          ]
          ++ modules;
        };

      mkHomeConfiguration =
        {
          pkgs,
          modules,
          extraSpecialArgs ? { },
        }:
        home-manager.lib.homeManagerConfiguration {
          inherit pkgs modules;
          extraSpecialArgs = extraSpecialArgs // flakeArgs;
        };

    in
    {
      darwinConfigurations.thrawnym1 = nix-darwin.lib.darwinSystem {
        modules = [
          ./hosts/thrawnym1/darwin.nix
          home-manager.darwinModules.home-manager
          {
            home-manager.extraSpecialArgs = flakeArgs // (import ./hosts/thrawnym1/default.nix);
            home-manager.users.thrawny = import ./hosts/thrawnym1/home.nix;
          }
        ];
      };

      nixosConfigurations = {
        thrawny-z13 = mkHost {
          system = "x86_64-linux";
          modules = [
            nixos-hardware.nixosModules.lenovo-thinkpad-z13-gen2
            ./hosts/thrawny-z13/default.nix
          ];
        };

        thrawny-desktop = mkHost {
          system = "x86_64-linux";
          modules = [
            nixos-hardware.nixosModules.common-cpu-amd
            ./hosts/desktop/default.nix
          ];
        };

        obelisk = mkHeadlessHost {
          system = "x86_64-linux";
          modules = [
            ./hosts/obelisk/default.nix
          ];
        };

        headless = mkHeadlessHost {
          system = "x86_64-linux";
          modules = [
            ./images/headless.nix
            ./modules/docker.nix
          ];
        };

        headless-docker = mkHeadlessHost {
          system = "x86_64-linux";
          modules = [
            ./images/headless.nix
            ./modules/docker.nix
          ];
        };

        headless-podman = mkHeadlessHost {
          system = "x86_64-linux";
          modules = [
            ./images/headless.nix
            ./modules/podman.nix
          ];
        };
      };

      devShells =
        let
          mkDevShell =
            pkgs:
            pkgs.mkShell {
              packages = with pkgs; [
                bashInteractive
                # `just check` must also work from launchd's minimal PATH.
                bun
                # Mission control's API view helpers and their tests.
                go
                python3
                nodejs
                pnpm
                fd
                jq
                ripgrep
                coreutils
                findutils
                gnugrep
                gnused
                git
                openssh
                llm-agents.packages.${pkgs.stdenv.hostPlatform.system}.claude-code
                llm-agents.packages.${pkgs.stdenv.hostPlatform.system}.pi
                biome
                just
                uv
                ruff
                ty
                pkg-config
                nixd
                nixfmt
                statix
                deadnix
                nvd
                stylua
                selene
                lua-language-server
                cachix
              ];
            };
        in
        {
          x86_64-linux.default = mkDevShell nixpkgs.legacyPackages.x86_64-linux;
          aarch64-linux.default = mkDevShell nixpkgs.legacyPackages.aarch64-linux;
          aarch64-darwin.default = mkDevShell nixpkgs.legacyPackages.aarch64-darwin;
        };

      formatter =
        let
          mkFormatter =
            pkgs:
            pkgs.writeShellApplication {
              name = "treefmt";
              runtimeInputs = [
                pkgs.treefmt
                pkgs.nixfmt
              ];
              text = ''
                treefmt "$@"
              '';
            };
        in
        {
          x86_64-linux = mkFormatter nixpkgs.legacyPackages.x86_64-linux;
          aarch64-linux = mkFormatter nixpkgs.legacyPackages.aarch64-linux;
          aarch64-darwin = mkFormatter nixpkgs.legacyPackages.aarch64-darwin;
        };

      packages =
        lib.genAttrs
          [
            "x86_64-linux"
            "aarch64-linux"
            "aarch64-darwin"
          ]
          (
            system:
            let
              pkgs = nixpkgs.legacyPackages.${system};
            in
            {
              quotabar = quotabar.packages.${system}.default;
              direnvrc = direnvAssets.rcFor pkgs;
              shell-clipboard-image = pkgs.callPackage ./packages/shell-clipboard-image.nix { };
              hyprland-lua-stubs = pkgs.callPackage ./packages/hyprland-lua-stubs.nix { };
              nvim = import ./lib/nvim-package.nix {
                inherit
                  lazy-nvim-nix
                  nvim-auto-save
                  nvim-baml-syntax
                  nvim-codediff
                  nvim-git-conflict
                  nvim-monokai-pro
                  pkgs
                  ;
              };

              # Expensive builds that `just cache` pushes to Cachix.
              cache-bundle = pkgs.linkFarmFromDrvs "cache-bundle" [
                hunk.packages.${system}.default
              ];
            }
            // lib.optionalAttrs pkgs.stdenv.hostPlatform.isLinux {
              keepawake = pkgs.callPackage ./packages/keepawake.nix { };
            }
            // lib.optionalAttrs (system == "aarch64-darwin") {
              inherit (nix-darwin.packages.${system}) darwin-rebuild;
              linux-builder = import ./packages/linux-builder.nix { inherit pkgs; };
            }
          );

      # thrawnym1 is retained for migration/rollback (it switches via nix-darwin);
      # jonaslergell is Home-Manager-only, with no darwinConfiguration.
      homeConfigurations = {
        thrawnym1 = mkHomeConfiguration {
          pkgs = nixpkgs.legacyPackages.aarch64-darwin;
          modules = [ ./hosts/thrawnym1/home.nix ];
          extraSpecialArgs = import ./hosts/thrawnym1/default.nix;
        };
        jonaslergell = mkHomeConfiguration {
          pkgs = nixpkgs.legacyPackages.aarch64-darwin;
          modules = [ ./hosts/jonaslergell/home.nix ];
          extraSpecialArgs = import ./hosts/jonaslergell/default.nix;
        };
      };
    };
}
