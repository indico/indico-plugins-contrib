# Profile Affiliation Review

This plugin allows Indico administrators to consolidate user profile affiliations
with the affiliations defined in the database.

In **Administration > Affiliations**, open **Review profile affiliations** and
select **Scan profiles** to load all eligible profiles. The scan considers
unlinked free-text affiliations and excludes deleted, pending, and system
accounts as well as profiles whose affiliation is synchronized from an identity
provider.

Suggestions use Indico's affiliation search. A sole suggestion is preselected
when the profile text matches its name, short code, or an alias after
normalization. Profiles without candidates are hidden by default. Turn off
**Hide profiles with no matches** to see them marked as **No match found**.
Options show the organization's country, short name, and aliases when available.

Review the suggestions, clear or change individual selections as needed, and
select **Apply selected affiliations** to approve up to 250 changes at a time.
If more exact matches are available, the next batch is preselected from the
same scan for you to review.

The plugin skips profiles whose affiliation text has changed or that are no
longer eligible, and skips affiliations that are no longer active. Applied
changes appear in the affected user's Indico profile log, including the
administrator and the affiliation link. If the affiliation text changes, the
log also shows the previous text and the canonical name.
Users can still enter affiliations as free text.

## Changelog

### 3.3

- Add on-demand affiliation suggestions, manual approval, and profile audit logging.
