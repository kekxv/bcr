#!/usr/bin/env python3
"""
Run Bazel tests according to presubmit.yml configuration.
"""

import argparse
import json
import os
import yaml

from presubmit_platforms import (
  get_configured_platforms,
  get_task_platforms,
)
import subprocess
import sys
import tempfile
import shutil
import re
from pathlib import Path

from registry import resolve_within, validate_path_component


MODULE_BAZEL_DEPS_KEYS = ('module_bazel_deps', 'extra_bazel_deps')
MODULE_BAZEL_EXTRA_KEYS = ('module_bazel_extra', 'module_bazel_append', 'extra_module_bazel')
DENIED_BAZEL_FLAG_PREFIXES = (
  '--action_env', '--repo_env', '--host_action_env', '--remote_header',
  '--remote_cache_header', '--remote_exec_header', '--credential_helper',
  '--bazelrc', '--config',
)
# Keep warnings, errors, and their raw diagnostic streams while suppressing
# Bazel's informational/debug/progress UI events by default.
DEFAULT_BAZEL_OUTPUT_FLAGS = (
  '--noshow_progress',
  '--ui_event_filters=-debug,-info,-progress',
)
DEFAULT_PLATFORMS = ('ubuntu', 'macos', 'windows')

BAZEL_ERROR_PATTERNS = (
  re.compile(r'\bERROR\b', re.IGNORECASE),
  re.compile(r'\bfatal error\b', re.IGNORECASE),
  re.compile(r'\berror\s+C\d+\b', re.IGNORECASE),
  re.compile(r'\bexception\b', re.IGNORECASE),
  re.compile(r'No repository visible', re.IGNORECASE),
  re.compile(r'Error loading option', re.IGNORECASE),
)


def validate_bazel_version(value: str) -> str:
  value = str(value)
  if not re.fullmatch(r'[0-9]+(?:\.[0-9x]+){0,2}', value):
    raise ValueError(f"Unsupported Bazel version: {value!r}")
  return value


def create_bazel_environment(bazel_version: str) -> dict[str, str]:
  """Return an environment that makes Bazelisk select the requested Bazel version."""
  env = os.environ.copy()
  env['USE_BAZEL_VERSION'] = bazel_version
  return env


def shutdown_bazel(env: dict[str, str]):
  """Stop the Bazel server using the same Bazelisk version as the next command."""
  return subprocess.run(
    ['bazel', 'shutdown', *DEFAULT_BAZEL_OUTPUT_FLAGS],
    env=env,
  )


def extract_bazel_errors(output: str, limit: int = 20) -> list[str]:
  """Extract concise, de-duplicated error lines from Bazel output."""
  errors = []
  seen = set()
  in_traceback = False
  for raw_line in output.splitlines():
    line = raw_line.strip()
    if re.match(r'^(?:ERROR|WARNING|INFO|DEBUG):', line):
      in_traceback = line.startswith('ERROR: Traceback')
    if not line or not (
        in_traceback or any(pattern.search(line) for pattern in BAZEL_ERROR_PATTERNS)):
      continue
    if line not in seen:
      seen.add(line)
      errors.append(line)
    if len(errors) == limit:
      break
  if errors:
    return errors

  # Some tools fail without an ERROR-prefixed diagnostic. Preserve a small
  # tail so the summary still contains actionable information.
  tail = [line.strip() for line in output.splitlines() if line.strip()]
  return tail[-5:]


def write_step_summary(platform: str, passed: list[str], failed: list[str],
                       skipped: list[str], bazel_failures: list[tuple[str, list[str]]]):
  """Write a valid Markdown summary for the current platform job."""
  summary_path = os.environ.get('GITHUB_STEP_SUMMARY')
  if not summary_path:
    return

  def inline(value: str) -> str:
    return str(value).replace('\\', '\\\\').replace('`', '\\`').replace('|', '\\|').replace('\n', ' ')

  def code_fence(errors: list[str]) -> str:
    longest = max((len(match.group(0)) for error in errors
                   for match in re.finditer(r'`+', error)), default=0)
    return '`' * max(3, longest + 1)

  lines = [f'### Bazel 测试结果：`{inline(platform)}`', '', '| 状态 | 数量 |',
           '| :--- | ---: |', f'| ✅ 通过 | {len(passed)} |',
           f'| ❌ 失败 | {len(failed)} |', f'| ⏭️ 跳过 | {len(skipped)} |', '']
  if failed:
    lines.extend(['#### 失败项', ''])
    lines.extend(f'- `{inline(item)}`' for item in failed)
    lines.append('')
    if bazel_failures:
      lines.extend(['#### Bazel 错误详情', ''])
      for label, errors in bazel_failures:
        lines.append(f'**{inline(label)}**')
        lines.append('')
        fence = code_fence(errors)
        lines.append(f'{fence}text')
        lines.extend(errors or ['Bazel command failed without diagnostics.'])
        lines.extend([fence, ''])
  else:
    lines.append('✅ 所有测试通过。')
    lines.append('')

  with open(summary_path, 'a', encoding='utf-8') as summary:
    summary.write('\n'.join(lines) + '\n')


def run_bazel_command(cmd: list[str], cwd: Path, env: dict[str, str]):
  """Run Bazel quietly and retain combined output for failure summaries."""
  return subprocess.run(
    cmd,
    cwd=cwd,
    env=env,
    stdout=subprocess.PIPE,
    stderr=subprocess.STDOUT,
    text=True,
    errors='replace',
  )


def validate_bazel_flags(flags, field_name: str) -> list[str]:
  if flags is None:
    return []
  if not isinstance(flags, list) or not all(isinstance(flag, str) for flag in flags):
    raise ValueError(f"{field_name} must be a list of strings")
  for flag in flags:
    if not flag.startswith('--') or flag.startswith(DENIED_BAZEL_FLAG_PREFIXES):
      raise ValueError(f"Disallowed {field_name} entry: {flag!r}")
  return flags


def validate_target(target: str) -> str:
  if not isinstance(target, str) or not (target.startswith('//') or target.startswith('@')):
    raise ValueError(f"Invalid Bazel target: {target!r}")
  if any(char in target for char in ('\n', '\r', '\x00')):
    raise ValueError(f"Invalid Bazel target: {target!r}")
  return target


def parse_args():
  parser = argparse.ArgumentParser(description='Run Bazel tests for BCR modules')
  parser.add_argument('--platform', required=True, help='Platform name (e.g., ubuntu, macos, windows, linux_arm64)')
  parser.add_argument('--changes-json', required=True, help='JSON file with changed modules')
  return parser.parse_args()


def get_github_runner_platform(platform_name: str) -> str:
  """Map presubmit platform to GitHub Actions runner OS."""
  mapping = {
    # Debian variants
    'debian10': 'linux',
    'debian11': 'linux',
    'debian12': 'linux',
    'debian13': 'linux',
    # Ubuntu variants
    'ubuntu': 'linux',
    'ubuntu2004': 'linux',
    'ubuntu2204': 'linux',
    'ubuntu2404': 'linux',
    'ubuntu2404_arm64': 'linux',
    'ubuntu_arm64': 'linux',
    'linux_arm64': 'linux',
    # macOS variants
    'macos': 'macos',
    'macos_arm64': 'macos',
    'macos14': 'macos',
    'macos15': 'macos',
    # Windows
    'windows': 'windows',
  }
  return mapping.get(platform_name, platform_name)


def should_run_for_platform(presubmit_platforms: list, current_platform: str) -> bool:
  """Check if current platform matches any of the presubmit platforms."""
  current_runner = get_github_runner_platform(current_platform)

  for p in presubmit_platforms:
    runner = get_github_runner_platform(p)
    if runner == current_runner:
      return True
  return False


def get_presubmit_platforms(matrix: dict, tasks: dict) -> list[str]:
  """Resolve the platforms needed by a presubmit configuration."""
  return get_configured_platforms(matrix, tasks, DEFAULT_PLATFORMS)


def _as_list(value):
  """Normalize scalar/list YAML values to a list."""
  if value is None:
    return []
  if isinstance(value, list):
    return value
  return [value]


def _quote_bazel_string(value) -> str:
  return json.dumps(str(value))


def _render_bazel_value(value) -> str:
  if isinstance(value, bool):
    return 'True' if value else 'False'
  if isinstance(value, (int, float)):
    return str(value)
  return _quote_bazel_string(value)


def render_bazel_dep(dep) -> str:
  """Render one module_bazel_deps entry as a bazel_dep(...) line."""
  if isinstance(dep, str):
    stripped = dep.strip()
    if stripped.startswith('bazel_dep('):
      return stripped
    raise ValueError(f"String module_bazel_deps entries must be complete bazel_dep(...) calls: {dep}")

  if not isinstance(dep, dict):
    raise ValueError(f"module_bazel_deps entries must be mappings or bazel_dep(...) strings: {dep}")

  if 'name' not in dep:
    raise ValueError(f"module_bazel_deps entry is missing required 'name': {dep}")

  ordered_keys = ['name', 'version', 'repo_name', 'dev_dependency', 'max_compatibility_level']
  parts = []

  for key in ordered_keys:
    if key in dep:
      parts.append(f"{key} = {_render_bazel_value(dep[key])}")

  for key in sorted(dep.keys()):
    if key not in ordered_keys:
      parts.append(f"{key} = {_render_bazel_value(dep[key])}")

  return f"bazel_dep({', '.join(parts)})"


def collect_module_bazel_deps(config: dict, task_config: dict) -> list:
  """Collect extra bazel_dep entries from top-level and task-level config."""
  deps = []
  for source in (config, config.get('test_module', {}), config.get('bcr_test_module', {}), task_config):
    if not isinstance(source, dict):
      continue
    for key in MODULE_BAZEL_DEPS_KEYS:
      deps.extend(_as_list(source.get(key)))
  return deps


def collect_module_bazel_extra(config: dict, task_config: dict) -> str:
  """Collect raw MODULE.bazel fragments from top-level and task-level config."""
  fragments = []
  for source in (config, config.get('test_module', {}), config.get('bcr_test_module', {}), task_config):
    if not isinstance(source, dict):
      continue
    for key in MODULE_BAZEL_EXTRA_KEYS:
      value = source.get(key)
      if value:
        fragments.append(str(value).strip())
  return "\n\n".join(fragments)


def create_test_module_content(module_name: str, version: str, config: dict, task_config: dict) -> str:
  """Create MODULE.bazel content for the temporary test workspace."""
  validate_path_component(module_name, 'module name')
  validate_path_component(version, 'version')
  lines = [
    'module(name = "test_workspace", version = "1.0.0")',
    '',
    f'bazel_dep(name = "{module_name}", version = "{version}")',
  ]

  extra_deps = collect_module_bazel_deps(config, task_config)
  if extra_deps:
    lines.append('')
    for dep in extra_deps:
      lines.append(render_bazel_dep(dep))

  extra_content = collect_module_bazel_extra(config, task_config)
  if extra_content:
    lines.extend(['', extra_content])

  lines.append('')
  return "\n".join(lines)


def run_bazel_tests(platform: str, changes_json_path: str = None, registry_path: Path = None):
  """Run bazel tests according to presubmit.yml for changed modules."""

  # Use current directory as registry if not specified
  if registry_path is None:
    registry_path = Path.cwd()

  # Ensure absolute path
  registry_path = registry_path.absolute()

  # Convert to file URL (Windows paths need forward slashes)
  # On Windows, D:\path becomes file:///D:/path
  registry_url = registry_path.as_uri()

  # Read detected changes
  if changes_json_path:
    changes_file = Path(changes_json_path)
  else:
    changes_file = registry_path / 'changes.json'

  if not changes_file.exists():
    print(f"Error: changes.json not found at {changes_file}", file=sys.stderr)
    return 1

  with open(changes_file) as f:
    changes = json.load(f)

  # Get all_changes or modified_versions or new_versions
  all_changes = changes.get('all_changes', {})
  if not all_changes:
    all_changes = changes.get('modified_versions', {})
  if not all_changes:
    all_changes = changes.get('new_versions', {})

  if not all_changes:
    print("No modules to test")
    return 0

  failed = []
  bazel_failures = []
  skipped = []
  passed = []

  for module_name, versions in all_changes.items():
    try:
      validate_path_component(module_name, 'module name')
    except ValueError as e:
      print(f"Invalid changes.json entry: {e}")
      failed.append(f"invalid module name: {module_name!r}")
      continue
    for version in versions:
      print(f"\n{'='*60}")
      print(f"Testing {module_name}@{version} on platform: {platform}")
      print(f"Registry path: {registry_path}")
      print('='*60)

      try:
        validate_path_component(version, 'version')
        presubmit_path = resolve_within(
          registry_path / 'modules', Path(module_name) / version / 'presubmit.yml')
      except ValueError as e:
        print(f"Invalid changes.json entry: {e}")
        failed.append(f"{module_name}@{version}: invalid path")
        continue

      if not presubmit_path.exists():
        print(f"[SKIP] presubmit.yml not found for {module_name}@{version}")
        skipped.append(f"{module_name}@{version}")
        continue

      # Read presubmit.yml
      with open(presubmit_path) as f:
        config = yaml.safe_load(f)

      if not isinstance(config, dict):
        print(f"Invalid test configuration: presubmit.yml must contain a YAML mapping")
        failed.append(f"{module_name}@{version}: invalid presubmit.yml")
        continue

      matrix = config.get('matrix', {})
      tasks = config.get('tasks', {})
      if not isinstance(matrix, dict) or not isinstance(tasks, dict):
        print("Invalid test configuration: 'matrix' and 'tasks' must be YAML mappings")
        failed.append(f"{module_name}@{version}: invalid presubmit.yml")
        continue

      try:
        presubmit_platforms = get_presubmit_platforms(matrix, tasks)
      except ValueError as e:
        print(f"Invalid test configuration: {e}")
        failed.append(f"{module_name}@{version}: invalid platform matrix")
        continue

      # Check if current platform is in the matrix
      if not should_run_for_platform(presubmit_platforms, platform):
        print(f"[SKIP] platform '{platform}' not in presubmit.yml matrix: {presubmit_platforms}")
        skipped.append(f"{module_name}@{version}:{platform}")
        continue

      print(f"[OK] Platform '{platform}' matched presubmit.yml matrix: {presubmit_platforms}")

      # Get all bazel versions from presubmit.yml and test each one
      bazel_versions = matrix.get('bazel', ['7.x'])
      if not isinstance(bazel_versions, list):
        print("Invalid test configuration: matrix.bazel must be a list")
        failed.append(f"{module_name}@{version}: invalid Bazel matrix")
        continue

      for bazel_ver in bazel_versions:
        try:
          bazel_ver = validate_bazel_version(bazel_ver)
        except ValueError as e:
          print(f"Invalid test configuration: {e}")
          failed.append(f"{module_name}@{version}: invalid Bazel version")
          continue
        print(f"\n>>> Testing with Bazel version: {bazel_ver} <<<")

        # Every Bazel invocation, including shutdown, must use the requested
        # Bazelisk version. Otherwise shutdown can start the repository's
        # default/latest Bazel before the actual build switches versions.
        env = create_bazel_environment(bazel_ver)
        shutdown_bazel(env)

        for task_name, task_config in tasks.items():
          if not isinstance(task_config, dict):
            print(f"  Invalid test configuration: task {task_name!r} must be a YAML mapping")
            failed.append(f"{module_name}@{version}: {task_name} (invalid task)")
            continue
          try:
            task_platforms = get_task_platforms(task_config, matrix)
          except ValueError as e:
            print(f"  Invalid test configuration: {e}")
            failed.append(f"{module_name}@{version}: {task_name} (invalid platforms)")
            continue
          if task_platforms is not None and not should_run_for_platform(task_platforms, platform):
            print(f"  [SKIP] Task '{task_name}' does not run on platform '{platform}'")
            continue
          build_targets = task_config.get('build_targets', [])
          test_targets = task_config.get('test_targets', [])

          # 支持 BCR 规范的 build_flags, test_flags，兼容 build_args/test_args 写法
          try:
            build_flags = validate_bazel_flags(
              task_config.get('build_flags', task_config.get('build_args', [])), 'build_flags')
            test_flags = validate_bazel_flags(
              task_config.get('test_flags', task_config.get('test_args', [])), 'test_flags')
          except ValueError as e:
            print(f"  Invalid test configuration: {e}")
            failed.append(f"{module_name}@{version}: {task_name} (invalid flags)")
            continue

          # 支持自定义的 bazelrc
          bazelrc_content = task_config.get('bazelrc', '')
          if bazelrc_content:
            print("  Invalid test configuration: custom bazelrc content is not allowed in CI")
            failed.append(f"{module_name}@{version}: {task_name} (custom bazelrc is not allowed)")
            continue

          if not build_targets and not test_targets:
            print(f"  No targets defined for task: {task_name}")
            continue

          print(f"\n  Task: {task_name}")

          # Create temporary test workspace (加上 task_name 防止不同 task 的 .bazelrc 互相污染)
          # Never derive a filesystem path from PR-controlled module/task names.
          test_dir = Path(tempfile.mkdtemp(prefix='bcr_test_'))

          # Create MODULE.bazel
          try:
            module_content = create_test_module_content(module_name, version, config, task_config)
          except ValueError as e:
            print(f"    Invalid MODULE.bazel test configuration: {e}")
            failed.append(f"{module_name}@{version}: {task_name} (invalid MODULE.bazel test configuration)")
            shutil.rmtree(test_dir, ignore_errors=True)
            continue
          (test_dir / "MODULE.bazel").write_text(module_content)
          print(f"    Created MODULE.bazel with {len(module_content.splitlines())} lines")

          # Create BUILD.bazel
          (test_dir / "BUILD.bazel").write_text('')

          # Create .bazelrc 如果存在配置
          bazelrc_file = test_dir / ".bazelrc"
          if bazelrc_content:
            bazelrc_file.write_text(bazelrc_content)
            print(f"    Created .bazelrc with {len(bazelrc_content.splitlines())} lines")
          elif bazelrc_file.exists():
            # 清理上次可能遗留的 .bazelrc
            bazelrc_file.unlink()

          # Run build targets
          for target in build_targets:
            # Replace ${{ }} variables
            try:
              actual_target = validate_target(target.replace('${{ module }}', module_name))
            except (AttributeError, ValueError) as e:
              print(f"    Invalid target: {e}")
              failed.append(f"{module_name}@{version}: invalid build target")
              continue

            print(f"\n    Building: {target}")

            cmd = ['bazel', 'build', actual_target,
                   '--registry=' + registry_url,
                   '--registry=https://bcr.bazel.build',
                   '--enable_bzlmod',
                   *DEFAULT_BAZEL_OUTPUT_FLAGS]

            # 附加 build args
            if build_flags:
              cmd.extend(build_flags)

            result = run_bazel_command(cmd, test_dir, env)

            if result.returncode != 0:
              errors = extract_bazel_errors(result.stdout)
              print(f"    FAILED: {errors[0] if errors else 'Bazel command failed'}")
              label = (f"{module_name}@{version}: task={task_name}, target={target}, "
                       f"platform={platform}, Bazel={bazel_ver}")
              failed.append(label)
              bazel_failures.append((label, errors))
            else:
              print(f"    SUCCESS")
              passed.append(
                f"{module_name}@{version}: task={task_name}, target={target}, "
                f"platform={platform}, Bazel={bazel_ver}")

          # Run test targets
          for target in test_targets:
            # Replace ${{ }} variables
            try:
              actual_target = validate_target(target.replace('${{ module }}', module_name))
            except (AttributeError, ValueError) as e:
              print(f"    Invalid target: {e}")
              failed.append(f"{module_name}@{version}: invalid test target")
              continue

            print(f"\n    Testing: {target}")

            cmd = ['bazel', 'test', actual_target,
                   '--registry=' + registry_url,
                   '--registry=https://bcr.bazel.build',
                   '--enable_bzlmod',
                   *DEFAULT_BAZEL_OUTPUT_FLAGS]

            # 测试通常也需要 build args 来进行编译
            if build_flags:
              cmd.extend(build_flags)
            # 附加 test args
            if test_flags:
              cmd.extend(test_flags)

            result = run_bazel_command(cmd, test_dir, env)

            if result.returncode != 0:
              errors = extract_bazel_errors(result.stdout)
              print(f"    FAILED: {errors[0] if errors else 'Bazel command failed'}")
              label = (f"{module_name}@{version}: task={task_name}, target={target}, "
                       f"platform={platform}, Bazel={bazel_ver}")
              failed.append(label)
              bazel_failures.append((label, errors))
            else:
              print(f"    SUCCESS")
              passed.append(
                f"{module_name}@{version}: task={task_name}, target={target}, "
                f"platform={platform}, Bazel={bazel_ver}")

          shutil.rmtree(test_dir, ignore_errors=True)

  # Summary
  print(f"\n{'='*60}")
  print(f"SUMMARY for platform: {platform}")
  print('='*60)

  if skipped:
    print(f"\n[SKIP] Skipped ({len(skipped)}):")
    for s in skipped:
      print(f"  - {s}")

  if passed:
    print(f"\n[PASS] Passed ({len(passed)}):")
    for p in passed:
      print(f"  - {p}")

  if failed:
    print(f"\n[FAIL] Failed ({len(failed)}):")
    for f in failed:
      print(f"  - {f}")
    if bazel_failures:
      print("\n[ERROR] Bazel diagnostics:")
      for label, errors in bazel_failures:
        print(f"  {label}")
        for error in errors:
          print(f"    {error}")
    write_step_summary(platform, passed, failed, skipped, bazel_failures)
    return 1
  else:
    print(f"\n[PASS] All tests passed!")
    write_step_summary(platform, passed, failed, skipped, bazel_failures)
    return 0


if __name__ == '__main__':
  args = parse_args()
  sys.exit(run_bazel_tests(args.platform, changes_json_path=args.changes_json))
