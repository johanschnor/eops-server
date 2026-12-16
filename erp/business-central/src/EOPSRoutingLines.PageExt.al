pageextension 50102 "EOPS Routing Lines" extends "Routing Lines"
{
    layout
    {
        addafter("Run Time")
        {
            field("EOPS kWh per Unit"; Rec."EOPS kWh per Unit")
            {
                ApplicationArea = Manufacturing;
                ToolTip = 'How many kWh this operation uses per unit on this work center. Measure it on the machine, with a meter during a test run, or leave it empty and EOPS estimates it from the work center''s running kW and the run time.';
            }
            field("EOPS Setup kWh"; Rec."EOPS Setup kWh")
            {
                ApplicationArea = Manufacturing;
                ToolTip = 'How many kWh a setup of this operation uses, for example heating a mould. Empty means none.';
            }
        }
    }
}
