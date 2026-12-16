pageextension 50100 "EOPS Work Center Card" extends "Work Center Card"
{
    layout
    {
        addlast(content)
        {
            group(EOPSEnergy)
            {
                Caption = 'Energy (EOPS)';

                field("EOPS Running kW"; Rec."EOPS Running kW")
                {
                    ApplicationArea = Manufacturing;
                    ToolTip = 'How many kW the work center uses while it runs. An estimate is enough to start; the meter can correct it later.';
                }
                field("EOPS Base kW"; Rec."EOPS Base kW")
                {
                    ApplicationArea = Manufacturing;
                    ToolTip = 'The part of the running kW that does not depend on the item: cooling, robot, compressed air.';
                }
                field("EOPS Operators"; Rec."EOPS Operators")
                {
                    ApplicationArea = Manufacturing;
                    ToolTip = 'How many operators the work center needs per running hour.';
                }
                field("EOPS Min. Run Hours"; Rec."EOPS Min. Run Hours")
                {
                    ApplicationArea = Manufacturing;
                    ToolTip = 'For furnaces, extruders and reactors: once the work center has started, it runs at least this many hours in a row. 0 = no limit.';
                }
                field("EOPS Min. Rest Hours"; Rec."EOPS Min. Rest Hours")
                {
                    ApplicationArea = Manufacturing;
                    ToolTip = 'Once the work center has stopped, it stays off at least this many hours before it starts again. 0 = no limit.';
                }
            }
        }
    }
}
