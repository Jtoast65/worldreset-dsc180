# Worked case for FY2025 budget reconciliation

This hand-built case follows the subject of the pilot's budget resolution candidate.
It asks for a short Forecast explaining where the path from a budget agreement to
enactment could stall. The Prediction time is February 1, 2025 at 11:59:59 p.m.
Eastern. The sub-questions apply to any qualifying FY2025 measure under the rules
below. Bill numbers assigned after the Prediction time appear only in the
evaluation evidence.

## Opening evidence

- The CBO outlook gives the January baseline for federal spending, revenues,
  deficits and debt. Its provider page is dated January 17, 2025. The pilot uses
  end of day Eastern as `available_at`. [CBO outlook](https://www.cbo.gov/publication/60870)
- The House Budget Committee gives its members' budget goals. Its page is dated
  January 27, 2025. The pilot uses end of day Eastern as `available_at`.
  [House Budget Committee release](https://budget.house.gov/press-release/house-budget-committee-members-show-unified-support-for-119th-congress-budget-goals)

Both provider dates precede the Prediction time. The present pages support the
calendar dates. The exact posting times and the historical page Vintages remain
unverified.

## Sub-questions and manual outcomes

Use inclusive Eastern calendar dates. For each milestone, resolve Yes if the
official evidence establishes that it occurred by the deadline. Resolve No only
if the relevant official coverage is complete through the deadline and establishes
no qualifying action. Use N/A if the rule cannot be applied because the evidence
is missing or insufficient.

| Sub-question | Deadline | Official evidence and manual outcome |
| --- | --- | --- |
| Will both chambers agree to the same FY2025 budget resolution containing reconciliation instructions? | April 30, 2025 | **Yes.** The House concurred in the Senate amendment to H. Con. Res. 14 on April 10. Title II contains the reconciliation instructions. [Enrolled resolution](https://www.govinfo.gov/app/details/BILLS-119hconres14enr) · [Congressional Record, p. D376](https://www.govinfo.gov/content/pkg/CREC-2025-04-10/pdf/CREC-2025-04-10-dailydigest.pdf#page=4) |
| Will the Senate pass a bill carrying out those FY2025 reconciliation instructions? | July 31, 2025 | **Yes.** The Senate passed amended H.R. 1 on July 1. The roll call identifies the bill as implementing Title II of H. Con. Res. 14. [Senate roll call 372](https://www.senate.gov/legislative/LIS/roll_call_votes/vote1191/vote_119_1_00372.htm) |
| Will a bill carrying out those FY2025 reconciliation instructions become law? | July 31, 2025 | **Yes.** H.R. 1 became Public Law 119-21 on July 4. The White House also published a signing announcement dated July 4. [Public law](https://www.govinfo.gov/app/details/PLAW-119publ21) · [Signing announcement](https://www.whitehouse.gov/releases/2025/07/president-trumps-one-big-beautiful-bill-is-now-the-law/) |

## WorldReset coverage

The QA branch has no registered Source for the congressional actions, Senate roll
call, or public law above. These are coverage Gaps for replay and automated
Resolution. The event dates and the Senate's vote time describe when actions
occurred. Establish the public availability of each exact Source payload before
assigning `available_at`. In particular, the public law's approval date does not
by itself establish when GovInfo published its law text. The next implementation
step is a separately reviewed Source covering the action evidence, with an
As-of visibility check immediately before and at the Record's `available_at`.
