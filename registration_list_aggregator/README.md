# Registration List Aggregator Plugin

This plugin adds two registration lists that cover several registration forms at once:

- **All registrations of an event:** every registration of every form of the event in one list. Event
  managers with the *registration* permission open it from the event's Registration page ("See all
  registrations").
- **All registrations of a category:** the registrations of every event in a category and its subcategories,
  for category managers, from the category's management menu ("Registrations").

Both lists can be filtered (form, event, state, check-in, tags, form fields with options...), searched by name,
email or `#id`, sorted and paged on the server, so they stay fast with many thousands of registrations. Form
fields with the same internal name share a column. Selected registrations can be checked in (event list) and
moderated (approve, reject, reset), also all the registrations matching the filters at once.

Plugins that restrict what a user sees in core's registration list (`filter_registration_list`, e.g. focal
points) restrict these lists the same way, and the columns plugins add to it (`registrant_list_items`) are shown
too.

## Changelog

### 3.3

- Initial release
