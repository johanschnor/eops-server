// The EOPS box first on the production planner's role center.
pageextension 50101 "EOPS Production Planner RC" extends "Production Planner Role Center"
{
    layout
    {
        addfirst(rolecenter)
        {
            part(EOPSActivities; "EOPS Activities")
            {
                ApplicationArea = All;
            }
        }
    }
}
