# Community launch checklist

This checklist tracks work needed before promoting the project widely. Check an item only after verifying it.

## Product and trust
- [ ] Fresh clone setup verified on Linux and macOS. (macOS verified; Linux only through CI)
- [x] Install and CLI examples verified from a clean environment. (macOS, Python 3.13, 2026-12-22; see docs/TEST_RESULTS.md)
- [x] CI is green, including dependency audits and browser tests. (run #38 on 949a70f; re-check on the commit you merge)
- [x] All public links and screenshots checked. (docs links and 12 external URLs checked; screenshots re-captured and compared)
- [ ] Data-source attribution and dataset licence reviewed.
- [ ] Security policy and supported-version policy reviewed.
- [ ] No production-readiness claims beyond evidence.

## Contributor experience
- [x] Contribution guide exists.
- [x] Code of conduct exists.
- [x] Security reporting instructions exist.
- [x] Bug and feature request templates exist.
- [x] Pull request template exists.
- [x] Support and discussion guidance exists.
- [ ] First-time contributor tasks reviewed and labelled accurately.
- [ ] Maintainer response expectations and capacity reviewed.

## Release
- [ ] Release notes prepared from merged changes.
- [ ] Version and package metadata checked. (blocked: the PyPI name `dqp` is taken; see docs/RELEASE_READINESS.md)
- [x] Wheel and source distribution built and inspected.
- [x] Package installation tested in a clean environment. (also a CI step now)
- [ ] PyPI publication performed only after maintainer approval.
- [ ] Release tag and GitHub release verified.

## Promotion
- [ ] Working demo link tested on desktop and mobile.
- [x] Short demo recording captures a real run. (scripts/record_demo.py; the video is not committed)
- [ ] Technical case study checked against repository evidence.
- [ ] Launch post reviewed for accuracy.
- [ ] Relevant communities' self-promotion rules checked before posting.

## Success measures
Track genuine users, repeat usage, external contributors, actionable issues, merged external pull requests, forks, and stars. Do not buy engagement or ask for artificial star exchanges.
