# Releasing LeanCert Action

LeanCert Action uses immutable semantic-version tags and a movable major
alias:

- `v1.0.2` identifies one exact released commit and is never moved.
- `v1` identifies the newest compatible v1 release so workflows can use
  `alerad/leancert-action@v1`.
- Security-sensitive consumers may pin the full commit SHA instead.

## Release procedure

1. Update every immutable SDK revision in `action.yml` and `README.md`.
2. Run:

   ```sh
   python3 -m unittest discover -s tests -v
   ruby -e "require 'yaml'; YAML.safe_load(File.read('action.yml'), aliases: true)"
   ```

3. Merge the change and wait for the GitHub Actions matrix to pass.
4. Create and push the next immutable patch tag:

   ```sh
   git tag -a v1.0.2 -m "LeanCert Action v1.0.2" <release-commit>
   git push origin v1.0.2
   ```

5. Create or update the major alias to the same commit:

   ```sh
   git tag -fa v1 -m "LeanCert Action v1" v1.0.2
   git push --force origin refs/tags/v1
   ```

6. Confirm both tags resolve to the same commit:

   ```sh
   git rev-parse 'v1.0.2^{}'
   git rev-parse 'v1^{}'
   ```

Never move or reuse an existing full release tag such as `v1.0.1`.
