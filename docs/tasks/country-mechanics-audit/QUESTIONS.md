# Country mechanics audit — questions

Current state: **ALL KNOWN CLASSIFICATION QUESTIONS RESOLVED.**

Final confirmations:
- Britain `Реконструкція флоту` stays manual: 20 ships → 50 finances is performed as two simple manual resource operations.
- Admin Approval is resolved by one SysAdmin on the next move.
- The originating Control Decision is already consumed before approval.
- Rejection uses an explicit failure branch when one exists; otherwise it has no effects.
- Rejection does not create a special persistent decision state such as `Rejected by SysAdmins`.
- SysAdmin may hot-fix a mistaken rejection by increasing that Control Decision's allowed uses.

If a new ambiguity is found while creating the corrected canonical country dossier, `Countries_to_implement.md`, or implementation code, stop and ask the user **before writing/implementing the ambiguous rule**.
