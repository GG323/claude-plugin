namespace Mini.Api.Repositories;

public class SupplierRepository : MapperRepository<Supplier>, ISupplierRepository
{
    public string GetSupplierName(int id)
    {
        return this.Where<Supplier>(new SupplierByIdSpecification(id)).Select(x => x.Id.ToString()).FirstOrDefault();
    }
}
