// For the planner who fetches, accepts and rejects move suggestions. Changing production orders also needs the user's
// normal manufacturing permissions.
permissionset 50101 "EOPS PLANNING USER"
{
    Assignable = true;
    Caption = 'EOPS move suggestions';
    Permissions =
        tabledata "EOPS Planning Setup" = RIM,
        tabledata "EOPS Move Suggestion" = RIMD,
        tabledata "EOPS Cue" = RIM,
        tabledata "EOPS Grid Tariff Period" = RIMD,
        tabledata "EOPS Meter Reading" = RIMD,
        table "EOPS Meter Reading" = X,
        page "EOPS Meter Readings" = X,
        table "EOPS Grid Tariff Period" = X,
        page "EOPS Grid Tariff Periods" = X,
        table "EOPS Cue" = X,
        page "EOPS Activities" = X,
        table "EOPS Planning Setup" = X,
        table "EOPS Move Suggestion" = X,
        page "EOPS Planning Setup" = X,
        page "EOPS Move Suggestions" = X,
        page "EOPS Move Suggestion History" = X,
        codeunit "EOPS Planning Client" = X,
        codeunit "EOPS Daily Fetch" = X;
}
