page 50110 "EOPS Planning Setup"
{
    Caption = 'EOPS Setup';
    PageType = Card;
    SourceTable = "EOPS Planning Setup";
    UsageCategory = Administration;
    ApplicationArea = All;
    InsertAllowed = false;
    DeleteAllowed = false;

    layout
    {
        area(Content)
        {
            group(Service)
            {
                Caption = 'Service';

                field("Service URL"; Rec."Service URL")
                {
                    ToolTip = 'The address of your EOPS server, for example https://eops.<name>.westeurope.azurecontainerapps.io.';
                }
                field(ApiKeyField; ApiKey)
                {
                    Caption = 'API Key';
                    ExtendedDatatype = Masked;
                    ToolTip = 'The key set as EOPS_API_NOEGLE on your EOPS server. It is stored encrypted and not shown again.';

                    trigger OnValidate()
                    begin
                        PlanningClient.SetApiKey(ApiKey);
                        ApiKey := MaskTxt;
                    end;
                }
                field("Last Fetched"; Rec."Last Fetched") { ToolTip = 'When the suggestions were last fetched.'; }
                field("Last Message"; Rec."Last Message") { ToolTip = 'The answer from the last fetch.'; MultiLine = true; }
            }
            group(Factory)
            {
                Caption = 'Factory';

                field("Price Area"; Rec."Price Area") { ToolTip = 'The electricity price area the factory is in. In Denmark it is DK1 west of the Great Belt and DK2 east of it. Every EU price zone, Norway and Switzerland are here; only Ireland needs an ENTSO-E key on the EOPS server.'; }
                field(Address; Rec.Address) { ToolTip = 'In Denmark the address is used to find the grid company and its tariff hour by hour. Outside Denmark use your own grid tariff instead.'; }
                field("Tariff Level"; Rec."Tariff Level") { ToolTip = 'The tariff level at the Danish grid company, for example B lav or C.'; }
                field("Shift Start Hour"; Rec."Shift Start Hour") { ToolTip = 'When the shift starts on weekdays.'; }
                field("Shift End Hour"; Rec."Shift End Hour") { ToolTip = 'When the shift ends on weekdays.'; }
                field("Weekend Staffed"; Rec."Weekend Staffed") { ToolTip = 'Whether there is staff at the weekend.'; }
                field("Hourly Wage"; Rec."Hourly Wage") { ToolTip = 'Hourly wage on the day shift, in local currency. 0 = default (260 DKK).'; }
                field("Overtime Premium %"; Rec."Overtime Premium %") { ToolTip = 'Premium in percent outside the shift.'; }
                field("Ship Hour"; Rec."Ship Hour") { ToolTip = 'When in the day the goods are collected.'; }
                field("Pallet Places"; Rec."Pallet Places") { ToolTip = 'Pallet places for finished goods. 0 = no limit.'; }
                field("Crew per Hour"; Rec."Crew per Hour") { ToolTip = 'Operators on duty, shared between the work centers. 0 = no limit.'; }
            }
            group(Electricity)
            {
                Caption = 'Power and Suggestions';

                field("Price Agreement"; Rec."Price Agreement") { ToolTip = 'Spot price hour by hour, or a fixed price per kWh. The grid tariff comes on top of both.'; }
                field("Fixed Price per kWh"; Rec."Fixed Price per kWh") { ToolTip = 'The fixed price without the grid tariff, when the price agreement is a fixed price.'; }
                field(Priority; Rec.Priority) { ToolTip = 'CO2 first: every suggestion saves CO2 without costing more. Price first: the other way round.'; }
                field("Max Suggestions"; Rec."Max Suggestions") { ToolTip = 'At most this many suggestions at a time.'; }
                field("Fetch Daily"; Rec."Fetch Daily") { ToolTip = 'Gets new suggestions on the job queue every weekday, so they are ready when the planner opens Business Central.'; }
                field("Fetch At"; Rec."Fetch At") { ToolTip = 'When the daily fetch runs. The next day''s prices in Europe are published around 13:00.'; }
                field("Window Hours"; Rec."Window Hours") { ToolTip = 'How many hours an order may at most be moved forward or back.'; }
            }
            group(GridTariff)
            {
                Caption = 'Own Grid Tariff';

                field("Own Grid Tariff"; Rec."Own Grid Tariff") { ToolTip = 'Use the base price and periods below as the grid tariff instead of looking it up by the Danish address. Needed outside Denmark when the grid tariff varies over the day.'; }
                field("Grid Tariff Base per kWh"; Rec."Grid Tariff Base per kWh") { ToolTip = 'What the grid tariff costs per kWh in every hour, without VAT, in local currency.'; }
            }
            part(TariffPeriods; "EOPS Grid Tariff Periods")
            {
                Caption = 'Grid Tariff Periods';
                ApplicationArea = All;
            }
        }
    }

    actions
    {
        area(Navigation)
        {
            action(Suggestions)
            {
                Caption = 'Move Suggestions';
                Image = Planning;
                RunObject = page "EOPS Move Suggestions";
                ToolTip = 'Open the list of move suggestions.';
            }
            action(MeterReadings)
            {
                Caption = 'Meter Readings';
                Image = Import;
                RunObject = page "EOPS Meter Readings";
                ToolTip = 'Import the factory''s meter readings from a CSV file, so the service learns each work center''s real power. Not needed in Denmark when the EOPS server reads Eloverblik.';
            }
        }
    }

    var
        PlanningClient: Codeunit "EOPS Planning Client";
        ApiKey: Text;
        MaskTxt: Label '••••••••', Locked = true;

    trigger OnOpenPage()
    begin
        Rec.GetSetup();
        if PlanningClient.HasApiKey() then
            ApiKey := MaskTxt;
    end;
}
