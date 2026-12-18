from __future__ import annotations

from LSP.plugin import ClientConfig
from LSP.plugin import LspPlugin
from LSP.plugin import OnPreStartContext
from LSP.plugin import PluginStartError
from lsp_utils import download_and_extract_github_asset
from lsp_utils import InstallDirectory
from typing import final
from typing_extensions import override
import re
import shutil
import subprocess

VERSION = "v0.50.24"
REPOSITORY = "Azure/bicep"
ASSET = "bicep-langserver.zip"
DOTNET_MIN_MAJOR = 10


@final
class Bicep(LspPlugin):
    @classmethod
    @override
    def on_pre_start_async(cls, context: OnPreStartContext) -> None:
        # Check dotnet first, so that a missing or old .NET is reported before the 65 MB server is downloaded.
        context.variables["dotnet_executable"] = cls.check_dotnet(context.configuration)
        install_dir = InstallDirectory(cls.plugin_storage_path, "server", VERSION)
        try:
            server_dir = install_dir.install(
                lambda path: download_and_extract_github_asset(REPOSITORY, VERSION, ASSET, path)
            )
        except Exception as ex:
            raise PluginStartError(f"Failed to install the Bicep language server: {ex}") from ex
        context.variables["server_path"] = str(server_dir / "Bicep.LangServer.dll")
        cls.remove_legacy_installation()

    @classmethod
    def remove_legacy_installation(cls) -> None:
        """Remove the server that previous releases extracted directly into the package storage."""
        storage_path = cls.plugin_storage_path
        version_file = storage_path / "VERSION"
        if not version_file.is_file():
            return
        install_dir_pattern = re.compile(r"server-[0-9a-f]{8}")
        removed_all = True
        for path in storage_path.iterdir():
            if path == version_file or install_dir_pattern.fullmatch(path.name):
                continue
            try:
                if path.is_dir():
                    shutil.rmtree(path)
                else:
                    path.unlink()
            except OSError:
                removed_all = False
        # The VERSION file goes last, so that files still locked by a running server (on Windows) are retried on the
        # next start.
        if removed_all:
            version_file.unlink()

    @classmethod
    def check_dotnet(cls, configuration: ClientConfig) -> str:
        """Return the dotnet executable to use. Raise PluginStartError when it is missing or too old."""
        dotnet = configuration.root_settings.get("dotnet_executable") or "dotnet"
        resolved = shutil.which(dotnet)
        if not resolved:
            raise PluginStartError(
                f"dotnet not found. Install .NET {DOTNET_MIN_MAJOR} "
                'or set "dotnet_executable" in the LSP-Bicep settings.'
            )
        try:
            result = subprocess.run(
                [resolved, "--list-runtimes"],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=15,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except Exception:
            return dotnet  # Could not ask. Let the server try to start.
        if result.returncode != 0:
            return dotnet
        runtimes = re.finditer(r"^Microsoft\.NETCore\.App (\d+)\.", result.stdout, re.MULTILINE)
        majors = [int(m.group(1)) for m in runtimes]
        if not majors:
            raise PluginStartError(
                f'No .NET runtime found by "dotnet --list-runtimes". Install .NET {DOTNET_MIN_MAJOR}.'
            )
        if max(majors) < DOTNET_MIN_MAJOR:
            raise PluginStartError(
                f".NET runtime {max(majors)} found, but Bicep needs {DOTNET_MIN_MAJOR} or newer. "
                f"Install .NET {DOTNET_MIN_MAJOR}."
            )
        return dotnet


def plugin_loaded() -> None:
    Bicep.register()


def plugin_unloaded() -> None:
    Bicep.unregister()
