/** The mark on a required field's label. Screen readers skip it: the field itself says it is
 *  required. */
export function RequiredMark() {
  return (
    <span aria-hidden="true" className="text-destructive">
      *
    </span>
  )
}
