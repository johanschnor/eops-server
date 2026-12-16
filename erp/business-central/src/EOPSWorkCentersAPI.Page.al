// Compiled against Business Central 29 symbols (al compile, CodeCop, PerTenantExtensionCop, UICop): no errors.
page 50103 "EOPS Work Centers API"
{
    PageType = API;
    APIPublisher = 'eops';
    APIGroup = 'planning';
    APIVersion = 'v1.0';
    EntityName = 'workCenter';
    EntitySetName = 'workCenters';
    SourceTable = "Work Center";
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
                field(number; Rec."No.") { }
                field(name; Rec.Name) { }
                field(capacity; Rec.Capacity) { }
                field(efficiency; Rec.Efficiency) { }
                field(unitOfMeasureCode; Rec."Unit of Measure Code") { }
                field(shopCalendarCode; Rec."Shop Calendar Code") { }
            }
        }
    }
}
