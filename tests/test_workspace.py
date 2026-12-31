from factory.workspace import find_commit, find_merge, run_git


def test_a_merge_is_found_between_other_changes_to_main(factory):
    """The version is a change to main from before the merge, or a later one."""
    repository = factory.repository

    def commit(message):
        run_git(repository, "commit", "--quiet", "--allow-empty", "--message", message)
        return find_commit(repository, "HEAD")

    run_git(repository, "checkout", "--quiet", "-b", "story")
    built = commit("Build")
    run_git(repository, "checkout", "--quiet", "main")
    commit("Before the merge")
    run_git(repository, "merge", "--quiet", "--no-ff", "--no-edit", "story")
    merged = find_commit(repository, "main")
    commit("After the merge")

    assert find_merge(repository, "main", built) == merged
