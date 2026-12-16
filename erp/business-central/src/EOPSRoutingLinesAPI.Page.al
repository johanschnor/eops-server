// Compiled against Business Central 29 symbols (al compile, CodeCop, PerTenantExtensionCop, UICop): no errors.
page 50102 "EOPS Routing Lines API"
{
    PageType = API;
    APIPublisher = 'eops';
    APIGroup = 'planning';
    APIVersion = 'v1.0';
    EntityName = 'routingLine';
    EntitySetName = 'routingLines';
    SourceTable = "Routing Line";
    ODataKeyFields = SystemId;
    Editable = false;
    InsertAllowed = false;
    ModifyAllowed = false;
    DeleteAllowed = false;
    DataAccessIntent = ReadOnly;

    layout
    {
        area(Content)
        {
            repeater(Records)
            {
                field(id; Rec.SystemId) { }
                field(routingNumber; Rec."Routing No.") { }
                field(versionCode; Rec."Version Code") { }
                field(operationNumber; Rec."Operation No.") { }
                field(type; Rec.Type) { }
                field(number; Rec."No.") { }
                field(workCenterNumber; Rec."Work Center No.") { }
                field(setupTime; Rec."Setup Time") { }
                field(setupTimeUnitOfMeasureCode; Rec."Setup Time Unit of Meas. Code") { }
                field(runTime; Rec."Run Time") { }
                field(runTimeUnitOfMeasureCode; Rec."Run Time Unit of Meas. Code") { }
                field(kwhPerUnit; Rec."EOPS kWh per Unit") { }
                field(setupKwh; Rec."EOPS Setup kWh") { }
            }
        }
    }
}
