"""Publish an already-approved artifact without running the packaged code."""

import hashlib


def prerelease(github, issue, candidate, content, check_approval):
    commit, digest = candidate["commit"], candidate["sha256"]
    if hashlib.sha256(content).hexdigest() != digest:
        raise ValueError("The approved ZIP checksum no longer matches")
    tag = f"pilot-{issue}-{commit[:12]}-{digest[:12]}"
    reference = github.ref("tags", tag)
    check_approval()
    if reference is None:
        reference = github.repo("/git/refs", method="POST", data={"ref": f"refs/tags/{tag}", "sha": commit})
    if reference["object"]["type"] != "commit" or reference["object"]["sha"] != commit:
        raise ValueError("Release tag already points to a different object")

    existing = [item for item in github.pages("/releases") if item["tag_name"] == tag]
    if len(existing) > 1:
        raise ValueError("More than one Release uses the candidate tag")
    release = (
        existing[0]
        if existing
        else github.repo(
            "/releases",
            method="POST",
            data={
                "tag_name": tag,
                "target_commitish": commit,
                "name": f"Pilot Issue #{issue} · {candidate['version']}",
                "body": f"Issue #{issue}\n\nCommit: `{commit}`\n\nZIP SHA-256: `{digest}`",
                "draft": True,
                "prerelease": True,
            },
        )
    )
    if not release["prerelease"]:
        raise ValueError("Candidate tag has a non-pilot Release")

    release_id = release["id"]
    assets = list(github.pages(f"/releases/{release_id}/assets"))
    if any(asset["name"] != "pilot.zip" for asset in assets) or len(assets) > 1:
        raise ValueError("Unexpected assets on the candidate Release")
    if assets and release["draft"] and assets[0]["state"] == "starter":
        # GitHub may leave an empty starter asset after an interrupted upload.
        check_approval()
        github.repo(f"/releases/assets/{assets[0]['id']}", method="DELETE")
        assets = []
    if assets:
        asset = assets[0]
    elif release["draft"]:
        check_approval()
        asset = github.upload_release_asset(release["upload_url"], "pilot.zip", content)
    else:
        raise ValueError("Published Release is missing the approved asset")
    if asset["state"] != "uploaded":
        raise ValueError("Release asset was not fully uploaded")
    actual = hashlib.sha256(github.download(f"/releases/assets/{asset['id']}")).hexdigest()
    if actual != digest:
        raise ValueError("Release asset bytes do not match the approved ZIP")

    if release["draft"]:
        check_approval()
        release = github.repo(
            f"/releases/{release_id}", method="PATCH", data={"draft": False, "prerelease": True}
        )
    if release["draft"] or not release["prerelease"] or not release.get("published_at"):
        raise ValueError("GitHub did not confirm the prerelease as published")
    return {"tag": tag, "url": release["html_url"], "asset_url": asset["browser_download_url"]}
