-- data fix for existing environments
UPDATE [dbo].[Supplier] SET [Id] = 2 WHERE [Id] = 1

IF NOT EXISTS (SELECT 1 FROM [dbo].[Configuration] WHERE [Name] = 'SupplierCleanupJobjob.CleanSuppliers()')
BEGIN
    INSERT INTO [dbo].[Configuration] ([Name], [Value]) VALUES ('SupplierCleanupJobjob.CleanSuppliers()', '0 3 * * *')
END
